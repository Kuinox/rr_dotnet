using System.Diagnostics;
using Microsoft.VisualStudio.Shared.VSCodeDebugProtocol;
using Microsoft.VisualStudio.Shared.VSCodeDebugProtocol.Messages;
using Newtonsoft.Json.Linq;
using RrDotNet.VisualStudio;

if (args.Length != 3) throw new ArgumentException("Use run.py to create the indexed fixture.");
var start = new ProcessStartInfo(args[0]) { UseShellExecute = false, RedirectStandardInput = true, RedirectStandardOutput = true };
start.ArgumentList.Add(args[1]);
start.ArgumentList.Add("dap");
using var adapter = Process.Start(start);
try
{
    var host = new SmokeHost(adapter.StandardInput.BaseStream, adapter.StandardOutput.BaseStream);
    // Bound even synchronous SDK requests in case the adapter stops responding.
    await Task.Run(() => Exercise(host, args[2])).WaitAsync(TimeSpan.FromSeconds(30));
    Console.WriteLine("PASS: shared cursor, conditional overview, stop notifications and session lifecycle");
}
finally
{
    if (!adapter.HasExited) adapter.Kill(entireProcessTree: true);
    adapter.WaitForExit();
}

static async Task Exercise(SmokeHost host, string history)
{
    host.RegisterEventType<InitializedEvent>(host.Preview);
    host.RegisterEventType<StoppedEvent>(host.Preview);
    host.RegisterEventType<TerminatedEvent>(host.Preview);
    host.Run();
    var extension = new IndexedProtocolExtension();
    extension.Initialize(host);
    ExpectNoSession();
    extension.RegisterCustomMessages(host, host);
    using var client = TimelineClient.Connect();
    using var changed = new SemaphoreSlim(0);
    EventHandler onChanged = (_, _) => changed.Release();
    client.Changed += onChanged;

    host.SendRequestSync(new InitializeRequest { AdapterID = "rr", LinesStartAt1 = true });
    host.SendRequestSync(new LaunchRequest { ConfigurationProperties = new() { ["history"] = history } });
    host.SendRequestSync(new ConfigurationDoneRequest());
    await ExpectChange();
    Task<JObject> Timeline() => client.RequestAsync("rr/timeline", new());
    int FrameLine() => host.SendRequestSync(new StackTraceRequest { ThreadId = 1 }).StackFrames.Single().Line;
    var timeline = await Timeline();
    Check((int)timeline["currentId"] == 1 && FrameLine() == 10, "initial cursor");
    var target = (int)timeline["hits"].Last["id"];
    Check(target == 3, "indexed hit IDs");
    var bp = host.SendRequestSync(new SetBreakpointsRequest {
        Source = new Source { Path = "Demo.cs" }, Breakpoints = [new SourceBreakpoint { Line = 20, Condition = "n == 3" }]
    });
    Check(bp.Breakpoints.Single().Verified, "conditional breakpoint verified");
    var overview = await client.RequestAsync("rr/overview", new JObject { ["breakpoints"] = true, ["buckets"] = 1 });
    Check((int)overview["buckets"][0]["count"] == 1, "condition selects one of two hits on line 20");
    try
    {
        await client.RequestAsync("rr/seek", new JObject { ["id"] = 999 });
        throw new Exception("Invalid seek unexpectedly succeeded");
    }
    catch (ProtocolException) { /* SDK error callback reached the client. */ }
    var seek = await client.RequestAsync("rr/seek", new JObject { ["id"] = target });
    await ExpectChange();
    Check((int)seek["currentId"] == target && (int)(await Timeline())["currentId"] == target && FrameLine() == 20, "seek updates debugger cursor");
    host.SendRequestSync(new StepBackRequest { ThreadId = 1 });
    await ExpectChange();
    Check((int)(await Timeline())["currentId"] == target - 1, "debugger step moves timeline cursor");
    client.Changed -= onChanged;
    client.Dispose();
    using var reconnected = TimelineClient.Connect();
    reconnected.Changed += onChanged;
    Check((int)(await reconnected.RequestAsync("rr/timeline", new()))["currentId"] == target - 1, "closing a pane leaves the session open");
    host.SendRequestSync(new DisconnectRequest());
    host.End();
    await ExpectChange();
    reconnected.Changed -= onChanged;
    extension.RegisterCustomMessages(host, host); // late registration cannot revive an ended session
    ExpectNoSession();
    await ExpectEnded();
    host.Stop();

    async Task ExpectEnded()
    {
        try { await reconnected.RequestAsync("rr/timeline", new()); }
        catch (InvalidOperationException) { return; }
        throw new Exception("Ended session still accepted a request");
    }

    async Task ExpectChange() => Check(await changed.WaitAsync(TimeSpan.FromSeconds(5)), "Changed notification");
}

static void ExpectNoSession()
{
    try { using var unexpected = TimelineClient.Connect(); }
    catch (InvalidOperationException) { return; }
    throw new Exception("Unexpected registered session");
}
static void Check(bool ok, string invariant)
{
    if (!ok) throw new Exception("Failed: " + invariant);
}
