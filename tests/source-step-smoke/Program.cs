using Point = (ulong Method, ulong CallerSP, string Document, int Line, int IL);

const int thread = 12;
Point start = (1, 0x2000, "file.cs", 10, 0);
Point sameLine = (1, 0x2000, "file.cs", 10, 4);
Point newLine = (1, 0x2000, "file.cs", 11, 7);
Point recursiveCaller = (1, 0x3000, "file.cs", 10, 0);
var step = new ExecutionResult(false, null, false, thread, 2, "end-stepping-range");

await Check("recursive return to same statement", "line", [start, recursiveCaller], 1);
await Check("line skips same-line IL change", "line", [start, sameLine, newLine], 2);
await Check("statement stops at changed IL", "statement", [start, start, sameLine], 2);
await Check("unknown initial location takes one instruction", "line", [null], 1);
await Check("lost source binding", "line", [start, start, null], 2);
await Check("different thread", "line", [start], 1, step with { ThreadId = thread + 1 });
await Check("inferior exit", "line", [start], 1, step with { Exited = true, ExitCode = 3 });
await Check("signal", "line", [start], 1, step with { Description = "signal-received: SIGINT" });
await Check("user breakpoint", "line", [start, start], 2, step with {
    HitBreakpoint = true, HitBreakpointIds = [41, 42], NativeBreakpointNumber = "3.1", Description = "breakpoint-hit"
});
await Check("pause during execution", "line", [start], 1, pauseAfter: 1);
if (SourceStep.MaxInstructions != 32) throw new Exception("Expected a 32-instruction budget");
await Check("stationary source exhausts budget", "line", [start], SourceStep.MaxInstructions);
Console.WriteLine("Source step smoke tests passed.");

async Task Check(string name, string granularity, Point?[] points, int expectedSteps,
    ExecutionResult? finalStop = null, int? pauseAfter = null)
{
    int count = 0;
    // The point follows the simulated PC, not the number of location queries.
    var result = await SourceStep.NextAsync(granularity, thread,
        () => Task.FromResult(points[Math.Min(count, points.Length - 1)]),
        () => {
            if (++count > expectedSteps) throw new Exception($"{name}: unexpected nexti #{count}");
            return Task.FromResult(count == expectedSteps ? finalStop ?? step : step);
        }, () => count == pauseAfter, () => { });
    if (count != expectedSteps) throw new Exception($"{name}: expected {expectedSteps} nexti, got {count}");
    var expected = finalStop ?? step;
    if (result.Exited != expected.Exited || result.ExitCode != expected.ExitCode ||
        result.ThreadId != expected.ThreadId || result.GdbThreadId != expected.GdbThreadId ||
        result.HitBreakpoint != expected.HitBreakpoint || result.NativeBreakpointNumber != expected.NativeBreakpointNumber ||
        !(result.HitBreakpointIds ?? []).SequenceEqual(expected.HitBreakpointIds ?? []))
        throw new Exception($"{name}: lost stop information: {result}");
}

// Mirrors the backend contract without pulling CLRMD, GDB or rr into the test.
internal sealed record ExecutionResult(bool Exited, int? ExitCode, bool HitBreakpoint,
    int? ThreadId, int? GdbThreadId, string Description, int[]? HitBreakpointIds = null,
    string? NativeBreakpointNumber = null);
