using System.Diagnostics;

internal static class SourceStep
{
    internal const int MaxInstructions = 32;
    private static readonly TimeSpan Budget = TimeSpan.FromSeconds(2);

    // Probe the stopped generation after each actual nexti. No temporary breakpoints,
    // speculative continue, or guesses about the successor of a branch/return.
    public static async Task<ExecutionResult> NextAsync(string granularity, int? thread,
        Func<Task<(ulong Method,ulong CallerSP,string Document,int Line,int IL)?>> location,
        Func<Task<ExecutionResult>> next, Func<bool> paused, Action arm)
    {
        var time = Stopwatch.StartNew();
        var start = await location();
        for (int i = 1; ; i++)
        {
            var result = await next();
            if (result.Exited || result.HitBreakpoint || paused() || result.Description != "end-stepping-range") return result;
            if (start is not {} origin) return result with { Description = "No active mapped managed sequence point; stepped one native instruction over." };
            if (thread == null || result.ThreadId != thread) return result with { Description = "Stopped on a different or unidentified thread; source step ended." };
            var current = await location();
            if (current is not {} p) return result with { Description = "Left mapped managed code; stopped at the native instruction." };
            if (p.Method != origin.Method || p.CallerSP != origin.CallerSP || p.Document != origin.Document || p.Line != origin.Line || (granularity != "line" && p.IL != origin.IL))
                return result with { Description = $"{p.Document}:{p.Line} (IL_{p.IL:x4})" };
            if (i >= MaxInstructions || time.Elapsed >= Budget)
                return result with { Description = $"Source-step search budget reached after {i} native step(s); still at the same source location." };
            // Arm before checking pause. A concurrent pause either prevents this
            // iteration or is latched by GDB until the next ^running acknowledgment.
            arm();
            if (paused()) return result;
        }
    }
}
