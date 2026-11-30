using System.Globalization;
using System.Text.Json;
using System.Text.RegularExpressions;
using Microsoft.Diagnostics.Runtime;

// Calls are serialized by the adapter. No CLRMD objects escape the stopped generation.
internal sealed class RrInspectionSession : IDisposable
{
    private Replay _replay;
    private readonly string? _program;
    private readonly Dictionary<string, List<Request>> _requests = new(StringComparer.Ordinal);
    private int _nextId;
    private record Request(int Id, int Line);
    private RrInspectionSession(string trace, string? program, Replay replay) =>
        (TracePath, _program, _replay) = (trace, program, replay);
    public string TracePath { get; }
    public string Event => _replay.Event.ToString(CultureInfo.InvariantCulture);
    public int ProcessId => _replay.Gdb.ProcessId;
    public RrGdbDataReader Reader => _replay.Reader;
    public IReadOnlyList<ModuleInfo> InterestingModules => Reader.Modules;
    public int ClrVersionCount => _replay.Target?.ClrVersions.Length ?? 0;
    public bool HeapCanWalk => _replay.Runtime?.Heap.CanWalkHeap ?? false;
    public ulong SystemStringMethodTable => _replay.Runtime?.Heap.GetTypeByName("System.String")?.MethodTable ?? 0;
    public IReadOnlyList<ManagedThreadInfo> ManagedThreads => _replay.Runtime?.Threads.Where(t => t.IsAlive && t.OSThreadId != 0).Select(t => new ManagedThreadInfo(checked((int)t.OSThreadId), checked((ulong)t.ManagedThreadId), t.OSThreadId, $"managed {t.ManagedThreadId} / os 0x{t.OSThreadId:x}")).ToArray() ?? [];

    public static async Task<RrInspectionSession> StartAsync(string tracePath, string replayEvent, string? program = null)
    {
        if (!long.TryParse(replayEvent, NumberStyles.None, CultureInfo.InvariantCulture, out var n) || n < 1)
            throw new ArgumentException("Expected a positive rr event number.");
        var trace = Path.GetFullPath(tracePath);
        return new(trace, program, await Replay.Open(trace, n, program));
    }

    private sealed class Replay(RrReplaySession rr, GdbMiClient gdb) : IDisposable
    {
        public readonly RrReplaySession Rr = rr;
        public readonly GdbMiClient Gdb = gdb;
        public RrGdbDataReader Reader { get; private set; } = null!;
        public long Event;
        public DataTarget? Target;
        public ClrRuntime? Runtime;
        public PortableSymbols? Symbols;
        public Dictionary<ulong, string> Native = new();
        public Dictionary<string, List<int>> Hits = new();
        public Dictionary<int, BoundBreakpoint> Bound = new();
        public static async Task<Replay> Open(string trace, long n, string? program)
        {
            var rr = await RrReplaySession.StartAsync(trace, n.ToString(CultureInfo.InvariantCulture));
            Replay? r = null;
            try
            {
                r = new Replay(rr, await GdbMiClient.ConnectAsync(rr.ExecutablePath, rr.Port));
                await r.Refresh(program);
                return r;
            }
            catch { if (r != null) r.Dispose(); else rr.Dispose(); throw; }
        }
        public async Task Refresh(string? program)
        {
            DropSnapshot();
            Event = await Gdb.CurrentEventAsync();
            Reader = new RrGdbDataReader(Gdb, Gdb.ProcessId);
            Target = new DataTarget(Reader, new DataTargetOptions());
            if (Target.ClrVersions.FirstOrDefault() is not { } clr) return;
            // Do not silently load a DAC from an unrelated installed runtime.
            var local = Path.Combine(Path.GetDirectoryName(clr.ModuleInfo.FileName) ?? "", "libmscordaccore.so");
            Runtime = File.Exists(local) ? clr.CreateRuntime(local) : clr.CreateRuntime();
            Symbols = new PortableSymbols(Runtime, program);
        }
        public void DropSnapshot()
        {
            Symbols = null;
            Runtime?.Dispose(); Runtime = null;
            Target?.Dispose(); Target = null;
        }
        public void Dispose() { try { DropSnapshot(); } finally { try { Gdb.Dispose(); } finally { Rr.Dispose(); } } }
    }

    public async Task<ExecutionResult> SeekAsync(long eventNumber)
    {
        if (eventNumber < 1) throw new ArgumentOutOfRangeException(nameof(eventNumber));
        // A new rr server avoids GDB's checkpoint-number vs event-number ambiguity and
        // ensures that seeking out of a process lifetime doesn't retain its breakpoints.
        var fresh = await Replay.Open(TracePath, eventNumber, _program);
        try { await Bind(fresh); }
        catch { fresh.Dispose(); throw; }
        var old = _replay; _replay = fresh; old.Dispose();
        return new(false, null, false, null, null, $"rr event {Event}", []);
    }

    public async Task<IReadOnlyList<BoundBreakpoint>> SetBreakpointsAsync(string source, IReadOnlyList<int> lines)
    {
        if (string.IsNullOrWhiteSpace(source)) throw new ArgumentException("Source path is required.");
        var old = _requests.GetValueOrDefault(source) ?? [];
        var requests = lines.Distinct().Select(l => old.FirstOrDefault(r => r.Line == l) ?? new Request(++_nextId, l)).ToList();
        if (requests.Count == 0) _requests.Remove(source); else _requests[source] = requests;
        await Bind(_replay);
        return lines.Select(line => _replay.Bound[requests.First(r => r.Line == line).Id]).ToArray();
    }

    public IReadOnlyList<BoundBreakpoint> Breakpoints => _replay.Bound.Values.ToArray();

    private async Task Bind(Replay replay)
    {
        var desired = new Dictionary<ulong, List<int>>();
        var bound = new Dictionary<int, BoundBreakpoint>();
        foreach (var (source, requests) in _requests)
            foreach (var request in requests)
            {
                string message = replay.Runtime == null ? "No managed runtime loaded at this event." : "No matching loaded JIT code and portable PDB sequence point at this event.";
                try
                {
                    foreach (var address in replay.Symbols?.Resolve(source, request.Line).Distinct() ?? [])
                    {
                        if (!desired.TryGetValue(address, out var ids)) desired.Add(address, ids = []);
                        ids.Add(request.Id);
                    }
                }
                catch (Exception e) when (e is InvalidOperationException or IOException or BadImageFormatException or ArgumentException) { message = e.Message; }
                bound.Add(request.Id, new(request.Id, request.Line, false, message));
            }
        foreach (var address in replay.Native.Keys.Except(desired.Keys).ToArray())
        {
            await replay.Gdb.CommandAsync($"-break-delete {replay.Native[address]}");
            replay.Native.Remove(address);
        }
        var hits = new Dictionary<string, List<int>>();
        foreach (var (address, ids) in desired)
        {
            if (!replay.Native.TryGetValue(address, out var number))
            {
                try
                {
                    var response = await replay.Gdb.CommandAsync($"-break-insert *0x{address:x}");
                    var m = Regex.Match(response, "bkpt=\\{number=\"([0-9]+)\"");
                    if (!m.Success) throw new InvalidOperationException("GDB did not acknowledge the native breakpoint.");
                    replay.Native[address] = number = m.Groups[1].Value;
                }
                catch (InvalidOperationException ex) { foreach (var id in ids.Where(i => !bound[i].Verified)) bound[id] = bound[id] with { Message = ex.Message }; continue; }
            }
            hits.Add(number, ids);
            foreach (var id in ids) bound[id] = bound[id] with { Verified = true, Message = null };
        }
        replay.Hits = hits; replay.Bound = bound;
    }

    public async Task<ExecutionResult> ExecuteAsync(string command, int? threadId)
    {
        if (threadId is > 0) Reader.SelectThread((uint)threadId.Value);
        var result = await _replay.Gdb.ExecuteAsync(command);
        var ids = result.NativeBreakpointNumber is { } number && _replay.Hits.TryGetValue(number, out var hit) ? hit.ToArray() : Array.Empty<int>();
        if (result.Exited) _replay.DropSnapshot();
        else
        {
            await _replay.Refresh(_program);
            await Bind(_replay);
        }
        return result with { HitBreakpointIds = ids, ThreadId = !result.Exited && result.GdbThreadId is { } tid ? Reader.GetOsThreadId(tid) ?? result.ThreadId : result.ThreadId };
    }

    public IReadOnlyList<ManagedStackFrameInfo> GetStackFrames(int threadId)
    {
        var thread = _replay.Runtime?.Threads.FirstOrDefault(t => t.OSThreadId == threadId);
        if (thread == null) return [];
        ManagedStackRootInfo[] roots;
        try { roots = thread.EnumerateStackRoots().Take(256).Select(CreateRootInfo).ToArray(); }
        catch (InvalidOperationException) { roots = []; }
        return thread.EnumerateStackTrace().Take(128).Select((f, depth) =>
        {
            var location = f.Method is { } method ? _replay.Symbols?.Locate(method, depth > 0 && f.InstructionPointer > 0 ? f.InstructionPointer - 1 : f.InstructionPointer) : null;
            return new ManagedStackFrameInfo(f.ToString() ?? "<unknown>", f.Kind.ToString(), f.InstructionPointer, f.StackPointer,
                f.Method?.MethodDesc ?? 0, f.Method?.MetadataToken ?? 0, roots.Where(r => FrameMatchesRoot(f, r)).ToArray(), location?.Path, location?.Line ?? 0, location?.Column ?? 0);
        }).ToArray();
    }
    // CLRMD can unwind to managed frames below native helpers. Never use a
    // caller's sequence point as the currently executing instruction.
    public async Task<(ulong Method, ulong CallerSP, string Document, int Line, int IL)?> CurrentStepPointAsync(int? tid)
    {
        if (_replay.Symbols is null || _replay.Runtime?.Threads.FirstOrDefault(t => t.OSThreadId == tid) is not {} thread) return null;
        try
        {
            using var frames = thread.EnumerateStackTrace().GetEnumerator();
            var frame = frames.MoveNext() ? frames.Current : null;
            if (frame?.Method is not {} method || _replay.Symbols.Locate(method, frame.InstructionPointer) is not {} p) return null;
            Reader.SelectThread((uint)tid!.Value);
            var response = await _replay.Gdb.CommandAsync("-data-evaluate-expression \"(unsigned long long)$pc\"");
            var pc = Mi.Field(Mi.Result(response), "value");
            bool parsed = pc?.StartsWith("0x", StringComparison.OrdinalIgnoreCase) == true ? Mi.Hex(pc, out var address) : ulong.TryParse(pc, out address);
            // The caller's SP is stable while this invocation changes its own SP.
            ulong callerSP = frames.MoveNext() ? frames.Current.StackPointer : 0;
            return parsed && address == frame.InstructionPointer ? (method.MethodDesc, callerSP, p.Path, p.Line, p.SequenceIL) : null;
        }
        catch (Exception ex) when (ex is InvalidOperationException or BadImageFormatException) { return null; }
    }

    public void PrepareExecution() => _replay.Gdb.PrepareExecution();
    public void Interrupt() => _replay.Gdb.Interrupt();
    public void Dispose() => _replay.Dispose();
    private static bool FrameMatchesRoot(ClrStackFrame frame, ManagedStackRootInfo root)
    {
        if (root.InstructionPointer == frame.InstructionPointer && root.StackPointer == frame.StackPointer)
        {
            return true;
        }

        return frame.Kind == ClrStackFrameKind.Runtime && root.StackPointer == frame.StackPointer;
    }

    private static ManagedStackRootInfo CreateRootInfo(ClrStackRoot root)
    {
        var obj = root.Object;
        return new ManagedStackRootInfo(
            Address: root.Address,
            ObjectAddress: obj.Address,
            InstructionPointer: root.StackFrame?.InstructionPointer ?? 0,
            StackPointer: root.StackFrame?.StackPointer ?? 0,
            RegisterName: root.RegisterName,
            RegisterOffset: root.RegisterOffset,
            TypeName: obj.Type?.Name ?? "<unknown>",
            DisplayValue: FormatObject(obj),
            Fields: ReadObjectFields(obj));
    }

    private static IReadOnlyList<ManagedObjectFieldInfo> ReadObjectFields(ClrObject obj)
    {
        if (!obj.IsValid || obj.Type is null)
        {
            return [];
        }

        var fields = new List<ManagedObjectFieldInfo>
        {
            new("address", $"0x{obj.Address:x16}", "address"),
            new("type", obj.Type.Name ?? "<unknown>", "string"),
            new("size", obj.Size.ToString(CultureInfo.InvariantCulture), "ulong"),
        };

        foreach (var field in obj.Type.Fields.Take(24))
        {
            try
            {
                fields.Add(new ManagedObjectFieldInfo(
                    field.Name ?? "<unnamed>",
                    ReadFieldValue(obj, field),
                    field.Type?.Name ?? field.ElementType.ToString()));
            }
            catch
            {
                fields.Add(new ManagedObjectFieldInfo(field.Name ?? "<unnamed>", "<unreadable>", field.ElementType.ToString()));
            }
        }

        return fields;
    }

    private static string ReadFieldValue(ClrObject obj, ClrInstanceField field)
        => field.ElementType switch
        {
            ClrElementType.Boolean => field.Read<bool>(obj.Address, interior: false).ToString(),
            ClrElementType.Char => field.Read<char>(obj.Address, interior: false).ToString(),
            ClrElementType.Int8 => field.Read<sbyte>(obj.Address, interior: false).ToString(CultureInfo.InvariantCulture),
            ClrElementType.UInt8 => field.Read<byte>(obj.Address, interior: false).ToString(CultureInfo.InvariantCulture),
            ClrElementType.Int16 => field.Read<short>(obj.Address, interior: false).ToString(CultureInfo.InvariantCulture),
            ClrElementType.UInt16 => field.Read<ushort>(obj.Address, interior: false).ToString(CultureInfo.InvariantCulture),
            ClrElementType.Int32 => field.Read<int>(obj.Address, interior: false).ToString(CultureInfo.InvariantCulture),
            ClrElementType.UInt32 => field.Read<uint>(obj.Address, interior: false).ToString(CultureInfo.InvariantCulture),
            ClrElementType.Int64 => field.Read<long>(obj.Address, interior: false).ToString(CultureInfo.InvariantCulture),
            ClrElementType.UInt64 => field.Read<ulong>(obj.Address, interior: false).ToString(CultureInfo.InvariantCulture),
            ClrElementType.NativeInt => $"0x{field.Read<nint>(obj.Address, interior: false).ToInt64():x}",
            ClrElementType.NativeUInt => $"0x{field.Read<nuint>(obj.Address, interior: false).ToUInt64():x}",
            ClrElementType.Float => field.Read<float>(obj.Address, interior: false).ToString(CultureInfo.InvariantCulture),
            ClrElementType.Double => field.Read<double>(obj.Address, interior: false).ToString(CultureInfo.InvariantCulture),
            ClrElementType.String => field.ReadString(obj.Address, interior: false) is { } s ? JsonSerializer.Serialize(s) : "null",
            _ when field.IsObjectReference => FormatObject(field.ReadObject(obj.Address, interior: false)),
            _ => $"0x{field.GetAddress(obj.Address):x16}",
        };

    private static string FormatObject(ClrObject obj)
    {
        if (obj.IsNull)
        {
            return "null";
        }

        if (!obj.IsValid)
        {
            return $"0x{obj.Address:x16} <invalid object>";
        }

        if (obj.Type?.IsString == true)
        {
            try
            {
                return $"{JsonSerializer.Serialize(obj.AsString(256))} @ 0x{obj.Address:x16}";
            }
            catch
            {
            }
        }

        return $"0x{obj.Address:x16} {obj.Type?.Name ?? "<unknown>"}";
    }

}
internal sealed record ManagedThreadInfo(int Id, ulong ManagedThreadId, uint OSThreadId, string Name);

internal sealed record ManagedStackFrameInfo(
    string Name,
    string Kind,
    ulong InstructionPointer,
    ulong StackPointer,
    ulong MethodDesc,
    int MetadataToken,
    IReadOnlyList<ManagedStackRootInfo> StackRoots, string? SourcePath, int Line, int Column);

internal sealed record ManagedStackRootInfo(
    ulong Address,
    ulong ObjectAddress,
    ulong InstructionPointer,
    ulong StackPointer,
    string? RegisterName,
    int RegisterOffset,
    string TypeName,
    string DisplayValue,
    IReadOnlyList<ManagedObjectFieldInfo> Fields);

internal sealed record ManagedObjectFieldInfo(string Name, string Value, string TypeName);

internal sealed record ExecutionResult(
    bool Exited,
    int? ExitCode,
    bool HitBreakpoint,
    int? ThreadId,
    int? GdbThreadId,
    string Description, int[]? HitBreakpointIds = null, string? NativeBreakpointNumber = null);
internal sealed record BoundBreakpoint(int Id, int Line, bool Verified, string? Message);
