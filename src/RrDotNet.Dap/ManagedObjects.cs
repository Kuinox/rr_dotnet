using System.Globalization;
using System.Text.Json;
using Microsoft.Diagnostics.Runtime;

// Address is nonzero only for expandable GC objects. No property getters, ToString
// overrides, target code or recursive graph walks are used during inspection.
internal sealed record ManagedValue(string Name, string Text, string Type, ulong Address = 0, int Named = 0, int Indexed = 0);

internal sealed class ManagedObjects(ClrRuntime runtime)
{
    internal const int PageSize = 128;
    private const int StringLimit = 256;
    private IDataReader Reader => runtime.DataTarget.DataReader;

    public ManagedValue Describe(string name, ulong address)
    {
        if (address == 0) return new(name, "null", "object");
        try
        {
            var obj = runtime.Heap.GetObject(address);
            if (!obj.IsValid || obj.Type is not {} t || t.IsFree) return Unreadable(name, "object");
            string type = t.Name ?? "<unknown>";
            if (t.IsString)
            {
                var text = obj.AsString(StringLimit + 1);
                if (text is null) return Unreadable(name, type);
                return new(name, text.Length > StringLimit ? JsonSerializer.Serialize(text[..StringLimit]) + "…" : JsonSerializer.Serialize(text), type);
            }
            if (t.IsArray)
            {
                int n = obj.AsArray().Length;
                return new(name, $"{type} (Length = {n}) @ 0x{address:x}", type, n > 0 ? address : 0, Indexed: n);
            }
            if (obj.IsBoxedValue && t.IsPrimitive)
                return Scalar(name, type, t.ElementType, checked(address + (ulong)Reader.PointerSize));
            int fields = t.Fields.Length;
            return new(name, $"{type} @ 0x{address:x}", type, fields > 0 ? address : 0, Named: fields);
        }
        catch (Exception ex) when (InspectionFailure(ex)) { return Unreadable(name, "object"); }
    }

    public IEnumerable<ManagedValue> Children(ulong address, int start, int count)
    {
        ArgumentOutOfRangeException.ThrowIfNegative(start);
        ArgumentOutOfRangeException.ThrowIfNegative(count);
        int limit = count == 0 ? PageSize : Math.Min(count, PageSize);
        if (address == 0) yield break;
        var obj = runtime.Heap.GetObject(address);
        if (!obj.IsValid || obj.Type is not {} t || t.IsString || t.IsFree) yield break;
        if (t.IsArray)
        {
            int n = obj.AsArray().Length;
            for (int j = 0; j < Math.Min(limit, n - start); j++)
            {
                int i = start + j;
                var name = $"[{i}]";
                ManagedValue value;
                try
                {
                    var element = t.ComponentType;
                    value = element == null ? Unreadable(name, "element") : ReadSlot(name, element.Name ?? "element", element.ElementType, element.IsObjectReference, t.GetArrayElementAddress(address, i));
                }
                catch (Exception ex) when (InspectionFailure(ex)) { value = Unreadable(name, "element"); }
                yield return value;
            }
        }
        else
        {
            foreach (var field in t.Fields.Skip(start).Take(limit))
            {
                string name = field.Name ?? "<unnamed>";
                ManagedValue value;
                try { value = ReadSlot(name, field.Type?.Name ?? field.ElementType.ToString(), field.ElementType, field.IsObjectReference, field.GetAddress(address)); }
                catch (Exception ex) when (InspectionFailure(ex)) { value = Unreadable(name, "field"); }
                yield return value;
            }
        }
    }

    private ManagedValue ReadSlot(string name, string type, ClrElementType element, bool reference, ulong slot)
    {
        if (slot == 0) return Unreadable(name, type);
        if (!reference) return Scalar(name, type, element, slot);
        if (!Reader.ReadPointer(slot, out var ptr)) return Unreadable(name, type);
        return ptr == 0 ? new(name, "null", type) : Describe(name, ptr);
    }

    private ManagedValue Scalar(string name, string type, ClrElementType element, ulong slot)
    {
        string Read<T>() where T : unmanaged => Reader.Read<T>(slot, out var v) ? Convert.ToString(v, CultureInfo.InvariantCulture)! : "<unreadable>";
        string text = element switch
        {
            ClrElementType.Boolean => Reader.Read<byte>(slot, out var b) ? (b != 0 ? "true" : "false") : "<unreadable>",
            ClrElementType.Char => Reader.Read<ushort>(slot, out var c) ? JsonSerializer.Serialize(((char)c).ToString()) : "<unreadable>",
            ClrElementType.Int8 => Read<sbyte>(), ClrElementType.UInt8 => Read<byte>(),
            ClrElementType.Int16 => Read<short>(), ClrElementType.UInt16 => Read<ushort>(),
            ClrElementType.Int32 => Read<int>(), ClrElementType.UInt32 => Read<uint>(),
            ClrElementType.Int64 => Read<long>(), ClrElementType.UInt64 => Read<ulong>(),
            ClrElementType.Float => Read<float>(), ClrElementType.Double => Read<double>(),
            ClrElementType.NativeInt => Reader.PointerSize == 8 ? Read<long>() : Read<int>(),
            ClrElementType.NativeUInt => Reader.PointerSize == 8 ? Read<ulong>() : Read<uint>(),
            _ => $"{type} @ 0x{slot:x} (inline value)",
        };
        return new(name, text, type);
    }
    private static ManagedValue Unreadable(string name, string type) => new(name, "<unreadable>", type);
    private static bool InspectionFailure(Exception ex) => ex is InvalidOperationException or ArgumentException or IOException or OverflowException or BadImageFormatException;
}
