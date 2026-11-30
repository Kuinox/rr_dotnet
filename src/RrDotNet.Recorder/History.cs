using System.Buffers;
using System.Globalization;
using System.Runtime.InteropServices;
using System.Runtime.CompilerServices;
using System.Text.Json;

namespace RrDotNet.Recorder;

public static class History
{
    private const int HistoryFd = 198;
    private static readonly object Gate = new();
    // 0: uninitialized, 1: recording, -1: disabled. All transitions happen under Gate.
    private static int state;
    private static bool captureStacks;
    // At most one idle workspace per process. Oversize records are still written
    // in full, but pay for their own workspace rather than pinning a high-water mark.
    private const int MaxCachedCapacity = 16 * 1024;
    private sealed class Workspace
    {
        public readonly ArrayBufferWriter<byte> Buffer = new(512);
        public readonly Utf8JsonWriter Writer;
        public Workspace() => Writer = new(Buffer);
    }
    private static Workspace? cached;

    public static void Hit(string file, int line, string method, string[] names, object?[] values)
        => Hit(file, line, method, names, values, -1);

    [MethodImpl(MethodImplOptions.NoInlining)]
    public static void Hit(string file, int line, string method, string[] names, object?[] values, int ilOffset)
    {
        if (Volatile.Read(ref state) < 0) return;
        lock (Gate)
        {
            try
            {
                if (state == 0) state = OpenHistory() ? 1 : -1;
                if (state < 0) return;

                // A monitor is reentrant; lease the pair rather than assuming that
                // even reflection during optional caller capture cannot reenter Hit.
                var workspace = cached ?? new Workspace();
                cached = null;
                var buffer = workspace.Buffer;
                var json = workspace.Writer;
                json.WriteStartObject();
                json.WriteNumber("thread", Environment.CurrentManagedThreadId);
                json.WriteNumber("osThread", gettid());
                json.WriteString("file", file);
                json.WriteNumber("line", line);
                json.WriteNumber("ilOffset", ilOffset);
                json.WriteString("method", method);
                json.WriteStartObject("values");
                for (int i = 0; i < Math.Min(names.Length, values.Length); i++)
                    WriteLocal(json, names[i], values[i]);
                json.WriteEndObject();
                if (captureStacks && CallerStack.Capture(method, out bool truncated) is { } callers)
                    CallerStack.Write(json, callers, truncated);
                json.WriteEndObject();
                json.Flush();
                buffer.GetSpan(1)[0] = (byte)'\n';
                buffer.Advance(1);
                nint written = WriteBytes(HistoryFd, buffer.WrittenSpan);
                if (written != buffer.WrittenCount)
                    Fatal("rr-dotnet: incomplete history write on fd 198; capture aborted\n"u8);
                if (buffer.Capacity <= MaxCachedCapacity)
                {
                    buffer.ResetWrittenCount();
                    json.Reset(buffer);
                    cached = workspace;
                }
            }
            catch (Exception)
            {
                // A failed probe must not unwind the instrumented program.
                Volatile.Write(ref state, -1);
            }
        }
    }

    // Format supported scalar slots into bounded scratch space. Whitelist exact
    // framework types: an arbitrary ISpanFormattable here could run application code.
    private static void WriteLocal(Utf8JsonWriter json, string name, object? value)
    {
        if (value is int or uint or long or ulong or short or ushort or byte or sbyte or float or double or char)
        {
            Span<char> scratch = stackalloc char[32]; // enough for decimal integers and round-trip IEEE values
            if (((ISpanFormattable)value).TryFormat(scratch, out int n, value is float or double ? "R" : default, CultureInfo.InvariantCulture))
            {
                json.WriteString(name, scratch[..n]);
                return;
            }
        }
        json.WriteString(name, Format(value));
    }

    // Only format framework types we know; in particular never dispatch a user's ToString.
    private static string Format(object? value) => value switch
    {
        null => "null",
        string s => s,
        char c => c.ToString(),
        bool b => b ? "true" : "false",
        byte or sbyte or short or ushort or int or uint or long or ulong or decimal or IntPtr or UIntPtr
            => ((IFormattable)value).ToString(null, CultureInfo.InvariantCulture),
        float f => f.ToString("R", CultureInfo.InvariantCulture),
        double d => d.ToString("R", CultureInfo.InvariantCulture),
        DateTime dt => dt.ToString("O", CultureInfo.InvariantCulture),
        DateTimeOffset dt => dt.ToString("O", CultureInfo.InvariantCulture),
        TimeSpan ts => ts.ToString("c", CultureInfo.InvariantCulture),
        Guid g => g.ToString("D"),
        Enum e => e.ToString("G"),
        _ => $"<{value.GetType().FullName}>"
    };

    private static bool OpenHistory()
    {
        if (!OperatingSystem.IsLinux()) return false;
        string? path = Environment.GetEnvironmentVariable("RR_DOTNET_HISTORY");
        if (string.IsNullOrEmpty(path)) return false;
        captureStacks = Environment.GetEnvironmentVariable("RR_DOTNET_STACKS") == "1";
        const int writeOnly = 1, create = 64, append = 1024, closeOnExec = 524288;
        int fd = open(path, writeOnly | create | append | closeOnExec, 0x180 /* 0600 */);
        if (fd < 0) return false;
        if (fd == HistoryFd) return true;
        try
        {
            // Claim the lowest FREE fd >= 198 atomically; check-then-dup2 could
            // overwrite an fd opened concurrently by another application thread.
            int reserved = fcntl(fd, 1030 /* F_DUPFD_CLOEXEC */, HistoryFd);
            if (reserved == HistoryFd) return true;
            if (reserved >= 0) close(reserved);
            Fatal("rr-dotnet: cannot reserve fd 198 for history; capture aborted\n"u8);
            return false;
        }
        finally { close(fd); }
    }

    private static void Fatal(ReadOnlySpan<byte> diagnostic)
    {
        // Do not invoke managed shutdown hooks or allow the application to swallow
        // a recording failure. The failed data write is never retried.
        try { WriteBytes(2, diagnostic); }
        finally { _exit(74); } // EX_IOERR
    }

    private static unsafe nint WriteBytes(int descriptor, ReadOnlySpan<byte> record)
    {
        fixed (byte* data = record) return write(descriptor, data, (nuint)record.Length);
    }

    [DllImport("libc")] private static extern int open([MarshalAs(UnmanagedType.LPUTF8Str)] string path, int flags, uint mode);
    [DllImport("libc")] private static extern void _exit(int code);
    [DllImport("libc")] private static extern int fcntl(int fd, int cmd, int arg);
    [DllImport("libc")] private static extern int close(int fd);
    [DllImport("libc")] private static extern int gettid();
    [DllImport("libc")] private static extern unsafe nint write(int fd, byte* data, nuint count);
}
