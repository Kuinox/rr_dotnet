using System.Text.Json;

internal sealed partial class ReplayAdapter
{
    private sealed record Value(string Name, string ValueText, string Type, int Reference = 0);
    private sealed record Frame(int Id, ManagedStackFrameInfo? Info);
    private readonly Dictionary<int, Value[]> values = [];
    private readonly Dictionary<int, Frame[]> stacks = [];
    private readonly Dictionary<int, object> scopes = [];
    private int lastHandle;
    private void ResetHandles() { values.Clear(); stacks.Clear(); scopes.Clear(); }
    private int Group(IEnumerable<Value> items) { var id = checked(++lastHandle); values[id] = items.ToArray(); return id; }
    private object Stack(JsonElement args)
    {
        var tid = Int(args, "threadId") ?? throw new ArgumentException("Thread required.");
        if (!stacks.TryGetValue(tid, out var frames))
        {
            frames = Session.GetStackFrames(tid).Select(f => new Frame(checked(++lastHandle), f)).ToArray();
            if (frames.Length == 0 && (tid == Session.ProcessId || Session.ManagedThreads.Any(t => t.Id == tid))) frames = [new(checked(++lastHandle), null)];
            stacks[tid] = frames;
        }
        int levels = Int(args, "levels") ?? 0;
        return new
        {
            totalFrames = frames.Length,
            stackFrames = frames.Skip(Int(args, "startFrame") ?? 0).Take(levels == 0 ? int.MaxValue : levels).Select(frame =>
        {
            var f = frame.Info; var path = f?.SourcePath;
            return new { id = frame.Id, name = f?.Name ?? "rr replay (no managed stack)", source = path == null ? null : new { path, name = Path.GetFileName(path) }, line = path == null ? 0 : f!.Line - (linesStartAt1 ? 0 : 1), column = path == null ? 0 : Math.Max(1, f!.Column) - (columnsStartAt1 ? 0 : 1), instructionPointerReference = f == null ? null : $"0x{f.InstructionPointer:x}" };
        }).ToArray()
        };
    }
    private object Scopes(JsonElement args)
    {
        var id = Int(args, "frameId") ?? throw new ArgumentException("Frame required.");
        if (scopes.TryGetValue(id, out var result)) return result;
        var frame = stacks.Values.SelectMany(f => f).FirstOrDefault(f => f.Id == id) ?? throw new ArgumentException("Unknown or stale frame.");
        var list = new List<object>();
        void Add(string name, IEnumerable<Value> children) => list.Add(new { name, variablesReference = Group(children), expensive = false });
        if (frame.Info is { } f)
        {
            Add("Managed frame", [new("method", f.Name, "method"), new("kind", f.Kind, "string"), new("IP", $"0x{f.InstructionPointer:x}", "address"), new("SP", $"0x{f.StackPointer:x}", "address"), new("metadata token", $"0x{f.MetadataToken:x}", "token")]);
            Add("GC roots", f.StackRoots.Select((r, i) => new Value(r.RegisterName != null ? $"{r.RegisterName}{r.RegisterOffset:+#;-#;}" : $"root {i}", r.DisplayValue, r.TypeName, r.Fields.Count == 0 ? 0 : Group(r.Fields.Select(v => new Value(v.Name, v.Value, v.TypeName))))));
        }
        Add("rr replay", [new("trace", Session.TracePath, "path"), new("event", Session.Event, "event"), new("recorded PID", Session.ProcessId.ToString(), "int"), new("CLR versions", Session.ClrVersionCount.ToString(), "int"), new("heap walkable", Session.HeapCanWalk.ToString(), "bool"), new("modules", Session.InterestingModules.Count.ToString(), "modules", Group(Session.InterestingModules.Select(m => new Value(Path.GetFileName(m.FileName), $"0x{m.ImageBase:x} {m.FileName}", "module"))))]);
        return scopes[id] = new { scopes = list };
    }
    private object Variables(JsonElement args)
    {
        if (!values.TryGetValue(Int(args, "variablesReference") ?? 0, out var vars)) throw new ArgumentException("Unknown or stale variable handle.");
        var count = Int(args, "count") ?? 0;
        return new { variables = vars.Skip(Int(args, "start") ?? 0).Take(count == 0 ? int.MaxValue : count).Select(v => new { name = v.Name, value = v.ValueText, type = v.Type, variablesReference = v.Reference }).ToArray() };
    }
}
