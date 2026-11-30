using System.Text.Json;

internal sealed partial class ReplayAdapter
{
    private sealed record Value(string Name, string ValueText, string Type, int Reference = 0, int? Named = null, int? Indexed = null);
    private sealed record Frame(int Id, int ThreadId, ManagedStackFrameInfo? Info);
    private readonly Dictionary<int, Frame> rootScopes = [];
    private readonly Dictionary<ulong, int> objectIds = [];
    private readonly Dictionary<int, ManagedValue> objects = [];
    private readonly Dictionary<int, Value[]> values = [];
    private readonly Dictionary<int, Frame[]> stacks = [];
    private readonly Dictionary<int, object> scopes = [];
    private int lastHandle;
    private void ResetHandles() { values.Clear(); stacks.Clear(); scopes.Clear(); rootScopes.Clear(); objectIds.Clear(); objects.Clear(); }

    private Value BindValue(ManagedValue value)
    {
        // A cycle or shared reference gets the same handle throughout this stop.
        int id = 0;
        if (value.Address != 0 && !objectIds.TryGetValue(value.Address, out id))
        {
            id = checked(++lastHandle);
            objectIds.Add(value.Address, id);
            objects.Add(id, value);
        }
        return new(value.Name, value.Text, value.Type, id, value.Named > 0 ? value.Named : null, value.Indexed > 0 ? value.Indexed : null);
    }
    private int Group(IEnumerable<Value> items) { var id = checked(++lastHandle); values[id] = items.ToArray(); return id; }
    private object Stack(JsonElement args)
    {
        var tid = Int(args, "threadId") ?? throw new ArgumentException("Thread required.");
        if (!stacks.TryGetValue(tid, out var frames))
        {
            frames = Session.GetStackFrames(tid).Select(f => new Frame(checked(++lastHandle), tid, f)).ToArray();
            if (frames.Length == 0 && (tid == Session.ProcessId || Session.ManagedThreads.Any(t => t.Id == tid))) frames = [new(checked(++lastHandle), tid, null)];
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
            int handle = checked(++lastHandle);
            rootScopes.Add(handle, frame);
            list.Add(new { name = "GC roots (not named locals)", variablesReference = handle, expensive = true });
        }
        Add("rr replay", [new("trace", Session.TracePath, "path"), new("event", Session.Event, "event"), new("recorded PID", Session.ProcessId.ToString(), "int"), new("CLR versions", Session.ClrVersionCount.ToString(), "int"), new("heap walkable", Session.HeapCanWalk.ToString(), "bool"), new("modules", Session.InterestingModules.Count.ToString(), "modules", Group(Session.InterestingModules.Select(m => new Value(Path.GetFileName(m.FileName), $"0x{m.ImageBase:x} {m.FileName}", "module"))))]);
        return scopes[id] = new { scopes = list };
    }
    private object Variables(JsonElement args)
    {
        var handle = Int(args, "variablesReference") ?? 0;
        int start = Int(args, "start") ?? 0, count = Int(args, "count") ?? 0;
        ArgumentOutOfRangeException.ThrowIfNegative(start);
        ArgumentOutOfRangeException.ThrowIfNegative(count);
        string? filter = Text(args, "filter");
        IEnumerable<Value> page;
        if (objects.TryGetValue(handle, out var obj))
        {
            var inspector = new ManagedObjects(Session.StoppedRuntime ?? throw new InvalidOperationException("No stopped managed runtime."));
            page = (obj.Indexed > 0 ? filter == "named" : filter == "indexed") ? [] : inspector.Children(obj.Address, start, count).Select(BindValue);
        }
        else if (rootScopes.TryGetValue(handle, out var frame))
        {
            var inspector = new ManagedObjects(Session.StoppedRuntime ?? throw new InvalidOperationException("No stopped managed runtime."));
            page = filter == "indexed" ? [] : Session.Roots(frame.ThreadId, frame.Info!).Skip(start).Take(count == 0 ? 256 : count).Select(r => BindValue(inspector.Describe(r.Name, r.Address)));
        }
        else if (values.TryGetValue(handle, out var group))
            page = filter == "indexed" ? [] : group.Skip(start).Take(count == 0 ? int.MaxValue : count);
        else throw new ArgumentException("Unknown or stale variable handle.");
        return new { variables = page.Select(v => new { name = v.Name, value = v.ValueText, type = v.Type, variablesReference = v.Reference, namedVariables = v.Named, indexedVariables = v.Indexed, presentationHint = new { attributes = new[] { "readOnly" } } }).ToArray() };
    }
}
