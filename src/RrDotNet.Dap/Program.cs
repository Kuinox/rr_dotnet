using System.Text.Json;

var wire = new DapWire(Console.OpenStandardInput(), Console.OpenStandardOutput());
await using var adapter = new ReplayAdapter(wire);
while (await wire.ReadAsync() is { } message)
{
    if (message.GetProperty("type").GetString() != "request") continue;
    if (!await adapter.DispatchAsync(message)) break;
}

internal sealed partial class ReplayAdapter(DapWire wire) : IAsyncDisposable
{
    private readonly SemaphoreSlim gate = new(1);
    private RrInspectionSession? session;
    private Task? movement;
    private volatile bool pauseRequested;
    private bool configurationDone, entryPending;
    private bool linesStartAt1 = true, columnsStartAt1 = true;
    private RrInspectionSession Session => session ?? throw new InvalidOperationException("No rr replay is loaded.");
    private static JsonElement Arg(JsonElement a, string key) => a.ValueKind == JsonValueKind.Object && a.TryGetProperty(key, out var v) ? v : default;
    private static string? Text(JsonElement a, string key) => Arg(a, key) is { ValueKind: JsonValueKind.String } v ? v.GetString() : null;
    private static int? Int(JsonElement a, string key) => Arg(a, key) is { ValueKind: JsonValueKind.Number } v && v.TryGetInt32(out var n) ? n : null;
    private static long EventNumber(JsonElement arg)
    {
        if (!long.TryParse(arg.ToString(), System.Globalization.NumberStyles.None, System.Globalization.CultureInfo.InvariantCulture, out var e) || e <= 0) throw new ArgumentException("event must be a positive rr event number");
        return e;
    }

    public async Task<bool> DispatchAsync(JsonElement request)
    {
        var command = request.GetProperty("command").GetString();
        var args = Arg(request, "arguments");
        if (command is "disconnect" or "terminate")
        {
            await StopMovementAsync();
            Close();
            await wire.ResponseAsync(request);
            await wire.EventAsync("terminated");
            return command != "disconnect";
        }
        await gate.WaitAsync();
        try
        {
            if (movement != null && command != "pause") throw new InvalidOperationException("Pause replay before inspecting or moving it.");
            switch (command)
            {
                case "initialize":
                    linesStartAt1 = Arg(args, "linesStartAt1").ValueKind != JsonValueKind.False;
                    columnsStartAt1 = Arg(args, "columnsStartAt1").ValueKind != JsonValueKind.False;
                    await wire.ResponseAsync(request, new { supportsConfigurationDoneRequest = true, supportsStepBack = true, supportsSteppingGranularity = true, supportsTerminateRequest = true });
                    await wire.EventAsync("initialized"); break;
                case "configurationDone":
                    configurationDone = true;
                    await wire.ResponseAsync(request);
                    if (entryPending) await EntryAsync();
                    break;
                case "launch":
                case "attach":
                    if (session != null) throw new InvalidOperationException("Replay already loaded.");
                    var trace = Text(args, "trace") ?? Text(args, "traceDir") ?? throw new ArgumentException("launch requires trace");
                    var pos = Arg(args, "event");
                    session = await RrInspectionSession.StartAsync(trace, (pos.ValueKind == JsonValueKind.Undefined ? 1 : EventNumber(pos)).ToString(System.Globalization.CultureInfo.InvariantCulture), Text(args, "assembly") ?? Text(args, "program"));
                    await ApplyPendingAsync();
                    await wire.ResponseAsync(request);
                    await wire.EventAsync("process", new { name = Path.GetFileName(trace), systemProcessId = Session.ProcessId, isLocalProcess = true, startMethod = command, pointerSize = 8 });
                    entryPending = true;
                    if (configurationDone) await EntryAsync();
                    break;
                case "rr/position": await wire.ResponseAsync(request, new { @event = EventNumberFromSession() }); break;
                case "rr/seek":
                    var dest = EventNumber(Arg(args, "event").ValueKind == JsonValueKind.Undefined ? Arg(args, "id") : Arg(args, "event"));
                    await Session.SeekAsync(dest);
                    ResetHandles(); await NotifyBindingChangesAsync();
                    await wire.ResponseAsync(request, new { @event = EventNumberFromSession() }); await StoppedAsync("goto", null); break;
                case "setBreakpoints":
                    await wire.ResponseAsync(request, new { breakpoints = await ReplaceBreakpointsAsync(args) }); break;
                case "threads":
                    var threads = Session.ManagedThreads.Select(t => new { id = t.Id, name = t.Name }).ToList();
                    if (threads.Count == 0) threads.Add(new { id = Session.ProcessId, name = "rr replay (no managed threads)" });
                    await wire.ResponseAsync(request, new { threads }); break;
                case "stackTrace": await wire.ResponseAsync(request, Stack(args)); break;
                case "scopes": await wire.ResponseAsync(request, Scopes(args)); break;
                case "variables": await wire.ResponseAsync(request, Variables(args)); break;
                case "continue":
                case "reverseContinue":
                case "stepBack":
                case "next":
                case "stepIn":
                case "stepOut":
                    var s = Session;
                    var thread = Int(args, "threadId");
                    var granularity = Text(args, "granularity") ?? (command == "next" ? "statement" : "instruction");
                    if (granularity is not ("instruction" or "statement" or "line")) throw new ArgumentException("Unknown stepping granularity.");
                    if (granularity != "instruction" && command != "next") throw new NotSupportedException("Live source granularity is available only for next. Select instruction granularity.");
                    await wire.ResponseAsync(request, command == "continue" ? new { allThreadsContinued = true } : null);
                    await wire.EventAsync("continued", new { threadId = thread ?? s.ProcessId, allThreadsContinued = true });
                    ResetHandles(); pauseRequested = false;
                    s.PrepareExecution();
                    movement = Task.Run(() => MoveAsync(s, command, thread, granularity));
                    break;
                case "pause":
                    if (movement != null) { pauseRequested = true; Session.Interrupt(); }
                    await wire.ResponseAsync(request); break;
                default:
                    throw new NotSupportedException($"Unsupported request: {command}");
            }
        }
        catch (Exception ex) { await wire.ResponseAsync(request, error: ex.Message); }
        finally { gate.Release(); }
        return true;
    }

    private long EventNumberFromSession() => long.Parse(Session.Event, System.Globalization.CultureInfo.InvariantCulture);
    private async Task EntryAsync() { entryPending = false; await StoppedAsync("entry", null); }
    private Task StoppedAsync(string reason, int? tid, string? description = null, int[]? hitBreakpointIds = null) => wire.EventAsync("stopped", new { reason, description, threadId = tid ?? Session.ManagedThreads.FirstOrDefault()?.Id ?? Session.ProcessId, allThreadsStopped = true, hitBreakpointIds });
    private async Task MoveAsync(RrInspectionSession s, string command, int? thread, string granularity)
    {
        ExecutionResult? result = null; Exception? failure = null;
        try
        {
            var mi = command switch { "continue" => "-exec-continue", "reverseContinue" => "-exec-continue --reverse", "stepBack" => "-exec-step-instruction --reverse", "next" => "-exec-next-instruction", "stepOut" => "-exec-finish", _ => "-exec-step-instruction" };
            result = command == "next" && granularity != "instruction"
                ? await SourceStep.NextAsync(granularity, thread, () => s.CurrentStepPointAsync(thread), () => s.ExecuteAsync(mi, thread), () => pauseRequested, s.PrepareExecution)
                : await s.ExecuteAsync(mi, thread);
        }
        catch (Exception ex) { failure = ex; }
        await gate.WaitAsync();
        try
        {
            if (result?.Exited == true) { await wire.EventAsync("exited", new { exitCode = result.ExitCode ?? 0 }); Close(); await wire.EventAsync("terminated"); }
            else if (failure is GdbCommandException rejected)
            {
                // An MI ^error before execution (e.g. finish at the outer frame)
                // leaves the replay stopped. Don't retry with a different command.
                await wire.EventAsync("output", new { category = "stderr", output = $"{rejected.Message}\n" });
                await StoppedAsync("pause", thread, rejected.Message);
            }
            else if (failure != null) { await wire.EventAsync("output", new { category = "stderr", output = $"Replay movement failed: {failure.Message}\n" }); Close(); await wire.EventAsync("terminated"); }
            else
            {
                var ids = ToDapIds(result!.HitBreakpointIds);
                await NotifyBindingChangesAsync();
                var reason = result.HitBreakpoint ? "breakpoint" : pauseRequested ? "pause" : result.Description.StartsWith("signal-received", StringComparison.Ordinal) ? "exception" : "step";
                await StoppedAsync(reason, result.ThreadId ?? thread, result.Description, ids.Length == 0 ? null : ids);
            }
        }
        finally { movement = null; gate.Release(); }
    }
    private async Task StopMovementAsync()
    {
        await gate.WaitAsync(); var task = movement;
        try { if (task != null) { pauseRequested = true; session?.Interrupt(); } } finally { gate.Release(); }
        if (task != null) await task;
    }
    private void Close() { session?.Dispose(); session = null; ResetHandles(); bindings.Clear(); configurationDone = false; entryPending = false; }
    public async ValueTask DisposeAsync() { await StopMovementAsync(); Close(); }
}
