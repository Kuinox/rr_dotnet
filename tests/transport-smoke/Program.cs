// Run on Linux with: dotnet run --project tests/transport-smoke
var fixture = Path.Combine(AppContext.BaseDirectory, "binfake");
Environment.SetEnvironmentVariable("PATH", fixture + ":" + Environment.GetEnvironmentVariable("PATH"));
var started = Path.Combine(Path.GetTempPath(), Guid.NewGuid().ToString("N"));
Environment.SetEnvironmentVariable("STARTED", started);
try
{
if (RrReplaySession.ParseLaunchLine("  'gdb' '-l' '10000' '-ex' 'set sysroot /' '-ex' 'target extended-remote 127.0.0.1:3232' '/tmp/app's fixture' ") != ("/tmp/app's fixture", 3232)) throw new Exception("rr 5.9 announcement");
if (RrReplaySession.ParseLaunchLine("  gdb '-ex' 'target extended-remote 127.0.0.1:4232' /tmp/old fixture") != ("/tmp/old fixture", 4232)) throw new Exception("rr 5.7 announcement");
if (RrReplaySession.ParseLaunchLine("  'gdb' '-ex' 'target extended-remote 10.1.2.3:3232' '/tmp/app'") != null) throw new Exception("Non-loopback announcement accepted");
using var gdb = await GdbMiClient.ConnectAsync("/foo", 1);
try { await gdb.CommandAsync("-test-error"); throw new Exception("Ignored ^error"); } catch (InvalidOperationException ex) when(ex.Message == "command \"failed\"") { }
if (await gdb.CurrentEventAsync() != 98764) throw new Exception("wrong position");
var bp = await gdb.ExecuteAsync("-exec-step");
if (bp.NativeBreakpointNumber != "19" || bp.GdbThreadId != 7) throw new Exception("wrong breakpoint");
var running = gdb.ExecuteAsync("-exec-continue");
using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(5));
while (!File.Exists(Environment.GetEnvironmentVariable("STARTED"))) await Task.Delay(10, timeout.Token);
gdb.Interrupt(); if (!(await running.WaitAsync(timeout.Token)).Description.Contains("SIGINT")) throw new Exception("failed interrupt");
try { await gdb.CommandAsync("-disconnect"); throw new Exception("Missing EOF"); } catch (IOException) { }
Console.WriteLine("MI transport fixture passed");
}
finally { File.Delete(started); }
