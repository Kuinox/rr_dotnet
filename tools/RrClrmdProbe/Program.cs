using System.Globalization;

var verify = args.FirstOrDefault() == "--verify-breakpoint";
if (verify ? args.Length != 7 : args.Length is < 1 or > 3)
{
    Console.Error.WriteLine("usage: RrClrmdProbe <rr-trace-dir> [event] [managed assembly]");
    Console.Error.WriteLine("       RrClrmdProbe --verify-breakpoint <trace> <event> <assembly> <source> <line> <forward|reverse>");
    return 2;
}
try
{
    var offset = verify ? 1 : 0;
    using var session = await RrInspectionSession.StartAsync(args[offset], args.ElementAtOrDefault(offset + 1) ?? "1", args.ElementAtOrDefault(offset + 2));
    Console.WriteLine($"{session.TracePath} at rr event {session.Event} (recorded pid {session.ProcessId})");
    if (verify)
    {
        var line = int.Parse(args[5], NumberStyles.None, CultureInfo.InvariantCulture);
        var command = args[6] switch { "reverse" => "-exec-continue --reverse", "forward" => "-exec-continue", _ => throw new ArgumentException("Use forward or reverse.") };
        var bp = (await session.SetBreakpointsAsync(args[4], [line])).Single();
        if (!bp.Verified) throw new InvalidOperationException(bp.Message);
        var stop = await session.ExecuteAsync(command, null);
        if (stop.Exited || stop.HitBreakpointIds?.Contains(bp.Id) != true)
            throw new InvalidOperationException($"Movement stopped without hitting requested breakpoint: {stop.Description}");
        Console.WriteLine($"Hit {args[4]}:{line} at rr event {session.Event} on OS thread {stop.ThreadId}");
    }
    Console.WriteLine($"CLR versions: {session.ClrVersionCount}; heap walkable: {session.HeapCanWalk}");
    foreach (var thread in session.ManagedThreads)
    {
        Console.WriteLine(thread.Name);
        foreach (var frame in session.GetStackFrames(thread.Id))
            Console.WriteLine($"  0x{frame.InstructionPointer:x} {frame.Name} {frame.SourcePath}:{frame.Line}");
    }
    return 0;
}
catch (Exception ex)
{
    Console.Error.WriteLine(ex.Message);
    return 1;
}
