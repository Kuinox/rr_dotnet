using System.Diagnostics;
using System.Reflection;
using System.Runtime.CompilerServices;
using System.Text.Json;

namespace RrDotNet.Recorder;

// For instrumented frames, keep the exact same method identity as a top-frame hit,
// including nested types, generics, overloads and compiler-generated methods.
[AttributeUsage(AttributeTargets.Method | AttributeTargets.Constructor, Inherited = false)]
public sealed class RecordedMethodAttribute(string signature) : Attribute
{
    public string Signature { get; } = signature;
}

internal static class CallerStack
{
    private const int Limit = 128;
    private static readonly ConditionalWeakTable<MethodBase, string> Names = new();

    internal readonly record struct Caller(string Method, string? File, int Line);

    [MethodImpl(MethodImplOptions.NoInlining)]
    internal static List<Caller>? Capture(string probedMethod, out bool truncated)
    {
        // Both this helper and Hit are NoInlining. Confirm the physical frame
        // rather than accidentally skipping its caller if the JIT used a tailcall.
        truncated = false;
        List<Caller>? callers = null;
        try
        {
            var trace = new StackTrace(skipFrames: 2, fNeedFileInfo: true);
            if (trace.GetFrame(0)?.GetMethod() is not { } top || Name(top) != probedMethod)
                return null;
            callers = new List<Caller>(Math.Min(Limit, trace.FrameCount - 1));
            for (int i = 1; i < trace.FrameCount; ++i)
            {
                var frame = trace.GetFrame(i);
                if (i > Limit || frame?.GetMethod() is not { } method)
                {
                    truncated = true;
                    break;
                }
                callers.Add(new(Name(method), frame.GetFileName(), frame.GetFileLineNumber()));
            }
        }
        catch (Exception)
        {
            // Optional reflection/PDB resolution must not lose the hit, or break
            // the writer halfway through the callers array. Keep the known prefix.
            truncated = true;
        }
        return callers;
    }

    internal static void Write(Utf8JsonWriter json, List<Caller> callers, bool truncated)
    {
        json.WriteStartArray("callers");
        foreach (var caller in callers)
        {
            json.WriteStartObject();
            json.WriteString("method", caller.Method);
            json.WriteString("file", caller.File);
            json.WriteNumber("line", caller.Line);
            json.WriteEndObject();
        }
        json.WriteEndArray();
        if (truncated) json.WriteBoolean("callersTruncated", true);
    }

    private static string Name(MethodBase method) => Names.GetValue(method, static m =>
        m.GetCustomAttribute<RecordedMethodAttribute>(inherit: false)?.Signature ??
        (m.DeclaringType is { } type ? $"{type.FullName}::{m}" : m.ToString() ?? m.Name));
}
