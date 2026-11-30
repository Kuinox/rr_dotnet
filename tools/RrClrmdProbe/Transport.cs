using System.Diagnostics;
using System.Globalization;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using Microsoft.Diagnostics.Runtime;

internal static class DebuggerProcess
{
    public static void Stop(Process process)
    {
        try
        {
            if (!process.HasExited) process.Kill(entireProcessTree: true);
            process.WaitForExit(5000);
        }
        catch (InvalidOperationException) when (process.HasExited) { }
        finally { process.Dispose(); }
    }
}

internal sealed class RrReplaySession(Process process, string executablePath, int port) : IDisposable
{
    private Process? _process = process;
    public string ExecutablePath { get; } = executablePath;
    public int Port { get; } = port;
    // rr 5.9 to_shell_string wraps every argument in single quotes but does NOT
    // escape quotes inside names. rr 5.7 prints the final executable verbatim.
    // This is a diagnostic, not a shell command. Never execute or unescape it.
    internal static (string Exe, int Port)? ParseLaunchLine(string line)
    {
        var m = Regex.Match(line, @"^\s*(?:'gdb'|gdb)\s+.*?'target extended-remote 127\.0\.0\.1:(\d+)'\s+(?:'(?<exe>/.*)'\s*|(?<exe>/.*))$");
        return m.Success && ushort.TryParse(m.Groups[1].Value, out var port) && port != 0
            ? (m.Groups["exe"].Value, port) : null;
    }

    public static async Task<RrReplaySession> StartAsync(string traceDir, string replayEvent)
    {
        var start = new ProcessStartInfo("rr") { RedirectStandardError = true, RedirectStandardOutput = true, UseShellExecute = false };
        foreach (var arg in new[] { "replay", "-q", "-h", "127.0.0.1", "-g", replayEvent, "-s", "0", Path.GetFullPath(traceDir) }) start.ArgumentList.Add(arg);
        start.Environment["LC_ALL"] = "C";
        var process = new Process { StartInfo = start };
        var ready = new TaskCompletionSource<(string Exe, int Port)>(TaskCreationOptions.RunContinuationsAsynchronously);
        var log = new StringBuilder();
        var awaitingCommand = false;
        void OnErrorLine(object sender, DataReceivedEventArgs e)
        {
            lock (log)
            {
                if (ready.Task.IsCompleted) return; // continue draining without buffering replay output
                if (e.Data is not { } line)
                {
                    ready.TrySetException(new IOException($"rr exited before announcing a replay server:\n{log}"));
                    return;
                }
                log.AppendLine(line);
                if (log.Length > 8192) log.Remove(0, log.Length - 8192);
                if (awaitingCommand && ParseLaunchLine(line) is {} endpoint) ready.TrySetResult(endpoint);
                awaitingCommand = line is "Launch debugger with" or "Launch gdb with";
            }
        }
        process.ErrorDataReceived += OnErrorLine;
        process.OutputDataReceived += (_, _) => { }; // drain, but never trust program stdout for endpoint discovery
        if (!process.Start()) { process.Dispose(); throw new IOException("Could not start rr"); }
        try
        {
            process.BeginOutputReadLine();
            process.BeginErrorReadLine();
            var endpoint = await ready.Task.WaitAsync(TimeSpan.FromSeconds(60));
            return new(process, endpoint.Exe, endpoint.Port);
        }
        catch { DebuggerProcess.Stop(process); throw; }
    }

    public void Dispose() { if (Interlocked.Exchange(ref _process, null) is { } p) DebuggerProcess.Stop(p); }
}

internal sealed class GdbCommandException(string message) : InvalidOperationException(message);

internal sealed class GdbMiClient(Process process) : IDisposable
{
    private readonly SemaphoreSlim _gate = new(1);
    private int _disposed, _token;
    public int ProcessId { get; private set; }
    private readonly object _motion = new();
    private bool _armed, _running, _interrupt;
    private CancellationTokenSource? _runDeadline;

    // Call before dispatching movement to a worker so an early pause (before
    // ^running) is remembered. A late pause must not affect the next command.
    public void PrepareExecution() { lock (_motion) { _armed = true; _interrupt = false; } }
    public void Interrupt()
    {
        lock (_motion)
        {
            if (!_armed || _interrupt || _disposed != 0) return;
            _interrupt = true;
            if (_running)
            {
                _runDeadline!.CancelAfter(TimeSpan.FromSeconds(15));
                SignalInterrupt();
            }
        }
    }
    [DllImport("libc", EntryPoint = "kill", SetLastError = true)]
    private static extern int Kill(int pid, int signal);
    private void SignalInterrupt()
    {
        // Synchronous GDB cannot process another MI request during continue;
        // SIGINT goes only to our debugger, which interrupts the remote target.
        if (!process.HasExited && Kill(process.Id, 2) != 0 && Marshal.GetLastPInvokeError() != 3)
            throw new IOException("Failed to interrupt gdb");
    }

    public static async Task<GdbMiClient> ConnectAsync(string executablePath, int port)
    {
        var start = new ProcessStartInfo("gdb") { RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true, UseShellExecute = false };
        foreach (var arg in new[] { "--nx", "--quiet", "-l", "10000", "--interpreter=mi2", "--", executablePath }) start.ArgumentList.Add(arg);
        start.Environment["LC_ALL"] = "C";
        var process = Process.Start(start) ?? throw new IOException("Could not start gdb");
        var client = new GdbMiClient(process);
        try
        {
            process.BeginErrorReadLine(); // never mix non-MI stderr with protocol records
            await client.CommandAsync("-gdb-set pagination off");
            await client.CommandAsync("-gdb-set confirm off");
            await client.CommandAsync("-gdb-set sysroot /");
            await client.CommandAsync($"-target-select extended-remote 127.0.0.1:{port}");
            var groups = await client.CommandAsync("-list-thread-groups");
            var id = Regex.Match(Mi.Result(groups), "\\bpid=\"(\\d+)\"");
            if (!int.TryParse(id.Groups[1].Value, out var pid) || pid <= 0) throw new InvalidDataException("No replay inferior pid in GDB thread groups");
            client.ProcessId = pid;
            return client;
        }
        catch { client.Dispose(); throw; }
    }

    public Task<string> ConsoleCommandAsync(string command) => CommandAsync("-interpreter-exec console \"" + command.Replace("\\", "\\\\").Replace("\"", "\\\"") + "\"");
    public Task<string> RawCommandAsync(string command) => CommandAsync(command);
    public async Task<string> CommandAsync(string command) => (await RequestAsync(command, false)).Response;
    public async Task<ExecutionResult> ExecuteAsync(string command) => ParseStopped((await RequestAsync(command, true)).Stop!);

    private async Task<(string Response, string? Stop)> RequestAsync(string command, bool executing)
    {
        if (command.Contains('\r') || command.Contains('\n')) throw new ArgumentException("Expected one MI command", nameof(command));
        await _gate.WaitAsync();
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(30));
        try
        {
            ObjectDisposedException.ThrowIf(_disposed != 0, this);
            if (executing) lock (_motion) _armed = true;
            var token = (++_token).ToString(CultureInfo.InvariantCulture);
            await process.StandardInput.WriteLineAsync((token + command).AsMemory(), timeout.Token);
            await process.StandardInput.FlushAsync(timeout.Token);
            var output = new StringBuilder();
            string? stop = null;
            var accepted = false;
            while (!accepted || (executing && stop is null))
            {
                var line = await process.StandardOutput.ReadLineAsync(timeout.Token) ?? throw new EndOfStreamException($"GDB exited during {command}");
                if (line.StartsWith(token + "^", StringComparison.Ordinal))
                {
                    var result = line[(token.Length + 1)..].Split(',', 2)[0];
                    if (result == "error") throw new GdbCommandException(Mi.Field(line, "msg") ?? line);
                    if (result is not ("done" or "connected" or "running")) throw new InvalidDataException($"Unexpected GDB response: {line}");
                    output.AppendLine(line);
                    accepted = true;
                    if (executing && stop == null) lock (_motion)
                    {
                        _runDeadline = timeout;
                        _running = true;
                        // Long forward/reverse continues need no deadline until
                        // the caller requests a pause or disconnect.
                        timeout.CancelAfter(_interrupt ? TimeSpan.FromSeconds(15) : Timeout.InfiniteTimeSpan);
                        if (_interrupt) SignalInterrupt();
                    }
                }
                else if (executing && line.StartsWith("*stopped", StringComparison.Ordinal)) stop = line;
                else if (!executing && line.StartsWith("~\"", StringComparison.Ordinal)) output.AppendLine(line);
                // The prompt is not a command completion marker. In async mode there
                // need not be a prompt after *stopped, and stops can precede ^done.
            }
            return (output.ToString(), stop);
        }
        catch (OperationCanceledException ex)
        {
            Dispose(); // Never attribute a late stop to the next execution request.
            throw new TimeoutException($"Timed out waiting for GDB: {command}", ex);
        }
        catch (IOException) { Dispose(); throw; }
        finally
        {
            if (executing) lock (_motion) { _armed = _running = _interrupt = false; _runDeadline = null; }
            _gate.Release();
        }
    }

    private bool _legacyWhen;
    public Task<long> CurrentEventAsync() => QueryEventAsync();
    public async Task<long> QueryEventAsync()
    {
        // Standalone gdb has not loaded rr's Python `when` command. Use the
        // same remote packet as the extension; the reply is hex-encoded text.
        var text = await Packet(_legacyWhen ? "7768656e" : "when:-1");
        if (!_legacyWhen && text.StartsWith("Command '' not found", StringComparison.Ordinal))
        {
            // rr <= 5.7 takes a hex-encoded command name and no tid.
            text = await Packet("7768656e");
            _legacyWhen = true;
        }
        var number = Regex.Match(text.Trim(), @"^(Current|Completed) event:\s*(\d+)$");
        if (long.TryParse(number.Groups[2].Value, out var value))
        {
            // 5.7 "Current" is current_trace_frame().time(); 5.9 "Completed"
            // is that value minus one. -g N waits until the current frame is > N.
            if (number.Groups[1].Value == "Completed") return value;
            if (value > 0) return value - 1;
        }
        throw new InvalidDataException($"Could not query rr event: {text.Trim()}");

        async Task<string> Packet(string args)
        {
            var output = Mi.Console(await ConsoleCommandAsync("maint packet qRRCmd:" + args));
            var reply = Regex.Match(output, "received: \"([A-Fa-f0-9]+)\"");
            return reply.Success && reply.Groups[1].Length % 2 == 0 ? Encoding.UTF8.GetString(Convert.FromHexString(reply.Groups[1].Value)) : output;
        }
    }

    public async Task<byte[]> ReadMemoryAsync(ulong address, int count)
    {
        var line = Mi.Result(await CommandAsync($"-data-read-memory-bytes 0x{address:x} {count}"));
        // Do not rebase a partial read across an inaccessible prefix/hole.
        var item = Mi.Objects(line, "memory").FirstOrDefault();
        if (item is null || !Mi.Hex(Mi.Field(item, "begin"), out var begin) || begin != address || Mi.Field(item, "contents") is not { } hex) return [];
        return Convert.FromHexString(hex);
    }

    private static ExecutionResult ParseStopped(string line)
    {
        var reason = Mi.Field(line, "reason") ?? "stopped";
        var code = Mi.Field(line, "exit-code");
        int? exitCode = null;
        if (!string.IsNullOrEmpty(code))
        {
            // GDB prints nonzero Unix exit codes in C octal notation.
            try { exitCode = Convert.ToInt32(code, code.StartsWith("0x") ? 16 : code.StartsWith('0') ? 8 : 10); }
            catch (Exception ex) when (ex is FormatException or OverflowException) { }
        }
        return new(reason.StartsWith("exited", StringComparison.Ordinal), exitCode, reason.Contains("breakpoint", StringComparison.Ordinal), null,
            int.TryParse(Mi.Field(line, "thread-id"), out var tid) ? tid : null,
            Mi.Field(line, "signal-name") is { } signal ? $"{reason}: {signal}" : reason, NativeBreakpointNumber: Mi.Field(line, "bkptno"));
    }

    public void Dispose() { if (Interlocked.Exchange(ref _disposed, 1) == 0) DebuggerProcess.Stop(process); }
}

// Small MI record reader: split only at the current nesting level. In
// particular a frame's nested id or a quoted `,msg=` isn't a result field.
internal static class Mi
{
    public static string Result(string response) => response.Split('\n').Last(s => Regex.IsMatch(s, @"^\d+\^"));
    public static string Console(string response) => string.Concat(response.Split('\n').Where(l => l.StartsWith("~\"", StringComparison.Ordinal)).Select(l => Unquote(l[1..].TrimEnd('\r'))));
    public static bool Hex(string? text, out ulong value) => ulong.TryParse(text?.StartsWith("0x", StringComparison.OrdinalIgnoreCase) == true ? text.AsSpan(2) : text.AsSpan(), NumberStyles.AllowHexSpecifier, CultureInfo.InvariantCulture, out value);
    public static string? Field(string record, string key) => Raw(record, key) is { } value && value.StartsWith('"') ? Unquote(value) : null;
    public static IEnumerable<string> Objects(string record, string key) => Items(record, key).Where(s => s.StartsWith('{'));
    public static IEnumerable<string> Items(string record, string key) => Raw(record, key) is { } list && list.StartsWith('[') && list.EndsWith(']') ? Split(list[1..^1]) : [];

    private static string? Raw(string record, string key)
    {
        var fields = record.StartsWith('{') ? record[1..^1] : record[(record.IndexOf(',') + 1)..];
        var prefix = key + "=";
        return Split(fields).FirstOrDefault(s => s.StartsWith(prefix, StringComparison.Ordinal))?[prefix.Length..];
    }
    private static IEnumerable<string> Split(string list)
    {
        var start = 0; var depth = 0; var quoted = false;
        for (var i = 0; i < list.Length; i++)
        {
            switch (list[i])
            {
                case '\\' when quoted: i++; break;
                case '"': quoted = !quoted; break;
                case '{' or '[' when !quoted: depth++; break;
                case '}' or ']' when !quoted: depth--; break;
                case ',' when !quoted && depth == 0: yield return list[start..i]; start = i + 1; break;
            }
        }
        if (start < list.Length) yield return list[start..];
    }
    public static string Unquote(string value)
    {
        if (value.Length < 2 || value[0] != '"' || value[^1] != '"') throw new InvalidDataException("Malformed MI string");
        var b = new StringBuilder();
        for (int i = 1; i < value.Length - 1; i++)
        {
            var c = value[i];
            if (c == '\\' && i + 1 < value.Length - 1)
            {
                c = value[++i];
                if (c is >= '0' and <= '7')
                {
                    int n = c - '0';
                    for (int j = 0; j < 2 && i + 1 < value.Length - 1 && value[i + 1] is >= '0' and <= '7'; j++) n = n * 8 + value[++i] - '0';
                    c = (char)n;
                }
                else c = c switch { 'n' => '\n', 'r' => '\r', 't' => '\t', _ => c };
            }
            b.Append(c);
        }
        return b.ToString();
    }
}

internal sealed class RrGdbDataReader : IDataReader, IDisposable
{
    private const int PageSize = 4096;
    private readonly GdbMiClient _gdb;
    private readonly Dictionary<ulong, byte[]> _pages = [];
    private readonly Dictionary<uint, int> _threads = [];
    private readonly Dictionary<int, string> _registers = [];
    private static readonly string[] Amd64Registers = "rax rcx rdx rbx rsp rbp rsi rdi r8 r9 r10 r11 r12 r13 r14 r15 rip eflags cs ss ds es fs gs".Split(' ');

    public RrGdbDataReader(GdbMiClient gdb, int processId)
    {
        _gdb = gdb; ProcessId = processId;
        var threads = Mi.Result(Command("-thread-info"));
        foreach (var thread in Mi.Objects(threads, "threads"))
        {
            var match = Regex.Match(Mi.Field(thread, "target-id") ?? "", @"\bLWP\s+(\d+)\b|\bThread\s+\d+\.(\d+)\b|^process\s+(\d+)$");
            if (match.Success && uint.TryParse(match.Groups.Values.Skip(1).First(g => g.Success).Value, out var os) && int.TryParse(Mi.Field(thread, "id"), out var id)) _threads[os] = id;
        }
        var names = Mi.Items(Mi.Result(Command("-data-list-register-names")), "register-names").Select(Mi.Unquote).ToArray();
        for (var i = 0; i < names.Length; i++) if (Amd64Registers.Contains(names[i])) _registers[i] = names[i];
        if (!_registers.ContainsValue("rip")) throw new NotSupportedException("Only AMD64 rr targets are supported");
        Mappings = ParseMappings(Mi.Console(_gdb.ConsoleCommandAsync("info proc mappings").GetAwaiter().GetResult()));
        Modules = Mappings.Where(m => m.Offset == 0 && m.FileName.StartsWith('/')).DistinctBy(m => m.Start)
            .Select(m => ModuleInfo.TryCreate(this, m.Start, m.FileName)).OfType<ModuleInfo>().OrderBy(m => m.ImageBase).ToArray();
    }

    public string DisplayName => "rr replay via gdb";
    public bool IsThreadSafe => false;
    public OSPlatform TargetPlatform => OSPlatform.Linux;
    public Architecture Architecture => Architecture.X64;
    public int ProcessId { get; }
    public int PointerSize => 8;
    public IReadOnlyList<ModuleInfo> Modules { get; }
    public IReadOnlyList<Mapping> Mappings { get; }
    public IEnumerable<ModuleInfo> EnumerateModules() => Modules;
    private string Command(string cmd) => _gdb.RawCommandAsync(cmd).GetAwaiter().GetResult();
    public void SelectThread(uint osThreadId)
    {
        if (!_threads.TryGetValue(osThreadId, out var id)) throw new InvalidOperationException($"No GDB thread for OS tid {osThreadId}");
        Command($"-thread-select {id}");
    }
    public int? GetOsThreadId(int gdbThreadId) => _threads.FirstOrDefault(p => p.Value == gdbThreadId).Key is > 0 and var os ? checked((int)os) : null;

    public bool GetThreadContext(uint threadID, uint contextFlags, Span<byte> context)
    {
        if (context.Length < AMD64Context.Size || !_threads.TryGetValue(threadID, out var id)) return false;
        var values = new Dictionary<string, ulong>();
        try
        {
            var record = Mi.Result(Command($"-data-list-register-values --thread {id} x {string.Join(' ', _registers.Keys)}"));
            foreach (var item in Mi.Objects(record, "register-values"))
                if (int.TryParse(Mi.Field(item, "number"), out var reg) && _registers.TryGetValue(reg, out var name) && Mi.Hex(Mi.Field(item, "value"), out var val)) values[name] = val;
        }
        catch (GdbCommandException) { return false; }
        // The DAC asks for a full CONTEXT on Linux. Report only the classes
        // actually captured, and never return a fabricated zero RIP/RSP.
        if (!Amd64Registers.Take(20).All(values.ContainsKey)) return false;
        context.Clear();
        ref var c = ref MemoryMarshal.AsRef<AMD64Context>(context);
        c.ContextFlags = AMD64Context.ContextControl | AMD64Context.ContextInteger;
        c.Rax = values["rax"]; c.Rbx = values["rbx"]; c.Rcx = values["rcx"]; c.Rdx = values["rdx"];
        c.Rsi = values["rsi"]; c.Rdi = values["rdi"]; c.Rbp = values["rbp"]; c.Rsp = values["rsp"];
        c.R8 = values["r8"]; c.R9 = values["r9"]; c.R10 = values["r10"]; c.R11 = values["r11"];
        c.R12 = values["r12"]; c.R13 = values["r13"]; c.R14 = values["r14"]; c.R15 = values["r15"];
        c.Rip = values["rip"]; c.EFlags = (int)values["eflags"]; c.Cs = (ushort)values["cs"]; c.Ss = (ushort)values["ss"];
        if (Amd64Registers.Skip(20).All(values.ContainsKey))
        {
            c.ContextFlags |= AMD64Context.ContextSegments;
            c.Ds = (ushort)values["ds"]; c.Es = (ushort)values["es"]; c.Fs = (ushort)values["fs"]; c.Gs = (ushort)values["gs"];
        }
        return true;
    }
    public void FlushCachedData() => _pages.Clear();
    public int Read(ulong address, Span<byte> buffer)
    {
        var total = 0;
        while (total < buffer.Length)
        {
            var page = address & ~(ulong)(PageSize - 1);
            if (!_pages.TryGetValue(page, out var bytes))
            {
                try { bytes = _gdb.ReadMemoryAsync(page, PageSize).GetAwaiter().GetResult(); }
                catch (GdbCommandException) { return total; }
                _pages[page] = bytes;
            }
            var offset = (int)(address - page);
            var count = Math.Min(bytes.Length - offset, buffer.Length - total);
            if (count <= 0) break;
            bytes.AsSpan(offset, count).CopyTo(buffer[total..]);
            total += count;
            if (ulong.MaxValue - address < (ulong)count) break;
            address += (ulong)count;
        }
        return total;
    }
    public bool Read<T>(ulong address, out T value) where T : unmanaged
    {
        value = default;
        var bytes = MemoryMarshal.AsBytes(MemoryMarshal.CreateSpan(ref value, 1));
        if (Read(address, bytes) == bytes.Length) return true;
        value = default; return false;
    }
    public T Read<T>(ulong address) where T : unmanaged => Read<T>(address, out var v) ? v : throw new InvalidOperationException($"Could not read {typeof(T).Name} at 0x{address:x}");
    public bool ReadPointer(ulong address, out ulong value) => Read(address, out value);
    public ulong ReadPointer(ulong address) => Read<ulong>(address);
    public void Dispose() => FlushCachedData();

    internal static IReadOnlyList<Mapping> ParseMappings(string text)
    {
        var mappings = new List<Mapping>();
        foreach (var line in text.Split('\n'))
        {
            // Newer GDB has a Perms column; older versions go straight to objfile.
            var m = Regex.Match(line.Trim(), @"^(0x[\da-fA-F]+)\s+(0x[\da-fA-F]+)\s+0x[\da-fA-F]+\s+(0x[\da-fA-F]+)(?:\s+([rwxps-]{4})(?=\s|$))?(?:\s+(.*))?$");
            if (m.Success && Mi.Hex(m.Groups[1].Value, out var start) && Mi.Hex(m.Groups[2].Value, out var end) && end > start && Mi.Hex(m.Groups[3].Value, out var offset))
                mappings.Add(new(start, end, offset, m.Groups[4].Value, m.Groups[5].Value));
        }
        return mappings;
    }
}

internal readonly record struct Mapping(ulong Start, ulong End, ulong Offset, string Perms, string FileName)
{
    public ulong Size => End - Start;
}
