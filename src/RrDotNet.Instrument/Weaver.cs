using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Mono.Cecil;
using Mono.Cecil.Cil;
using RrDotNet.Recorder;

namespace RrDotNet.Instrument;

public static class Weaver
{
    /// <summary>Weave a module loaded with portable symbols. Returns the number of probes.</summary>
    public static int Instrument(ModuleDefinition module, IReadOnlyList<string>? methodFilters = null)
    {
        ArgumentNullException.ThrowIfNull(module);
        MethodReference? hit = null;
        var signatureAttribute = module.ImportReference(typeof(RecordedMethodAttribute).GetConstructor([typeof(string)])!);
        var count = 0;
        foreach (var type in module.GetTypes())
        foreach (var method in type.Methods)
        {
            if (methodFilters is { Count: > 0 } &&
                !methodFilters.Any(filter => method.FullName.Contains(filter, StringComparison.Ordinal))) continue;
            if (!method.HasBody || !method.DebugInformation.HasSequencePoints) continue;
            var points = method.DebugInformation.SequencePoints.Where(p => !p.IsHidden).ToArray();
            if (points.Length == 0) continue;
            hit ??= module.ImportReference(typeof(History).GetMethod(nameof(History.Hit),
                [typeof(string), typeof(int), typeof(string), typeof(string[]), typeof(object[]), typeof(int)])!);
            var signature = new CustomAttribute(signatureAttribute);
            signature.ConstructorArguments.Add(new CustomAttributeArgument(module.TypeSystem.String, method.FullName));
            method.CustomAttributes.Add(signature);
            method.ImplAttributes = (method.ImplAttributes & ~MethodImplAttributes.AggressiveInlining) | MethodImplAttributes.NoInlining;
            InstrumentMethod(method, hit, points);
            count += points.Length;
        }
        return count;
    }

    private static void InstrumentMethod(MethodDefinition method, MethodReference hit, SequencePoint[] points)
    {
        var body = method.Body;
        var original = body.Instructions.ToArray();
        // Also normalize offsets on freshly constructed (not yet serialized) bodies.
        SetOffsets(original);
        var byOffset = original.ToDictionary(i => i.Offset);
        var probes = new Dictionary<Instruction, List<Instruction>>();
        foreach (var point in points)
        {
            if (!byOffset.TryGetValue(point.Offset, out var anchor))
                throw new InvalidDataException($"Sequence point is not on an instruction in {method.FullName} at IL_{point.Offset:x4}");
            // Prefixes and their instruction are an indivisible unit. In particular never
            // insert a call between constrained. and callvirt, or between volatile. and ldfld.
            while (anchor.Previous?.OpCode.OpCodeType == OpCodeType.Prefix) anchor = anchor.Previous;
            if (anchor.OpCode.Code == Code.Ret && anchor.Previous is { } call &&
                call.OpCode.Code is Code.Call or Code.Callvirt or Code.Calli)
            {
                for (var prefix = call.Previous; prefix?.OpCode.OpCodeType == OpCodeType.Prefix; prefix = prefix.Previous)
                    if (prefix.OpCode.Code == Code.Tail)
                        throw new NotSupportedException($"Cannot probe the return of an explicit tail call in {method.FullName}");
            }
            if (!probes.TryGetValue(anchor, out var probe)) probes.Add(anchor, probe = new());
            EmitHit(probe, method, point, hit);
        }

        // Reuse the *identity* of the replaced instruction for the first probe opcode.
        // Thus all incoming edges (including switch, filter, exclusive EH ends), PDB
        // sequence points and scope boundaries still refer to the start of the same block.
        // Rebuild in one pass rather than shifting a large Cecil collection per opcode.
        body.Instructions.Clear();
        foreach (var target in original)
        {
            target.OpCode = Widen(target.OpCode);
            body.Instructions.Add(target);
            if (!probes.TryGetValue(target, out var probe)) continue;
            var instruction = target.GetPrototype();
            target.OpCode = probe[0].OpCode;
            target.Operand = probe[0].Operand;
            for (int i = 1; i < probe.Count; i++) body.Instructions.Add(probe[i]);
            body.Instructions.Add(instruction);
        }
        SetOffsets(body.Instructions);
    }

    private static void SetOffsets(IEnumerable<Instruction> instructions)
    {
        int offset = 0;
        foreach (var i in instructions)
        {
            i.Offset = offset;
            offset = checked(offset + i.GetSize());
        }
    }

    private sealed record Capture(string Name, TypeReference Type, Instruction Load);

    private static void EmitHit(List<Instruction> il, MethodDefinition method, SequencePoint point, MethodReference hit)
    {
        var slots = new List<Capture>();
        // Resolve names before checking types: an unsupported inner variable must not
        // make us report a shadowed outer value under the same source name.
        var names = new HashSet<string>(StringComparer.Ordinal);
        // Without initlocals a lexical scope is not proof that a slot is safe to read.
        if (method.Body.InitLocals)
        {
            foreach (var scope in method.DebugInformation.GetScopes().Reverse()) // children before parents
            {
                if (scope.Start.Offset > point.Offset || (!scope.End.IsEndOfMethod && scope.End.Offset <= point.Offset)) continue;
                foreach (var v in scope.Variables)
                {
                    if (v.IsDebuggerHidden || string.IsNullOrEmpty(v.Name) || (uint)v.Index >= (uint)method.Body.Variables.Count) continue;
                    if (!names.Add(v.Name)) continue; // First PDB entry wins within a scope.
                    var local = method.Body.Variables[v.Index];
                    if (CanCapture(local.VariableType)) slots.Add(new(v.Name, local.VariableType, Instruction.Create(OpCodes.Ldloc, local)));
                }
            }
        }
        // Explicit arguments have lower precedence than locals. Never read implicit this.
        foreach (var p in method.Parameters)
            if (!string.IsNullOrEmpty(p.Name) && names.Add(p.Name) && CanCapture(p.ParameterType))
                slots.Add(new(p.Name, p.ParameterType, Instruction.Create(OpCodes.Ldarg, p)));
        // Entire sequence is stack-neutral, including on catch/filter entries and in expressions.
        il.Add(Instruction.Create(OpCodes.Ldstr, point.Document.Url));
        il.Add(Instruction.Create(OpCodes.Ldc_I4, point.StartLine));
        il.Add(Instruction.Create(OpCodes.Ldstr, method.FullName));
        il.Add(Instruction.Create(OpCodes.Ldc_I4, slots.Count));
        il.Add(Instruction.Create(OpCodes.Newarr, method.Module.TypeSystem.String));
        for (int i = 0; i < slots.Count; ++i)
        {
            il.Add(Instruction.Create(OpCodes.Dup));
            il.Add(Instruction.Create(OpCodes.Ldc_I4, i));
            il.Add(Instruction.Create(OpCodes.Ldstr, slots[i].Name));
            il.Add(Instruction.Create(OpCodes.Stelem_Ref));
        }
        il.Add(Instruction.Create(OpCodes.Ldc_I4, slots.Count));
        il.Add(Instruction.Create(OpCodes.Newarr, method.Module.TypeSystem.Object));
        for (int i = 0; i < slots.Count; ++i)
        {
            il.Add(Instruction.Create(OpCodes.Dup));
            il.Add(Instruction.Create(OpCodes.Ldc_I4, i));
            il.Add(slots[i].Load);
            var type = slots[i].Type;
            if (type.IsValueType) il.Add(Instruction.Create(OpCodes.Box, type));
            il.Add(Instruction.Create(OpCodes.Stelem_Ref));
        }
        // EmitHit runs before widening/insertion, so this identifies the original PDB point.
        il.Add(Instruction.Create(OpCodes.Ldc_I4, point.Offset));
        il.Add(Instruction.Create(OpCodes.Call, hit));
    }

    // Use only intrinsic signature types. Do not infer safety from a type name,
    // runtime value, resolved layout, or generic constraint.
    private static bool CanCapture(TypeReference type) => type.MetadataType is
        MetadataType.Boolean or MetadataType.Char or MetadataType.SByte or MetadataType.Byte or
        MetadataType.Int16 or MetadataType.UInt16 or MetadataType.Int32 or MetadataType.UInt32 or
        MetadataType.Int64 or MetadataType.UInt64 or MetadataType.IntPtr or MetadataType.UIntPtr or
        MetadataType.Single or MetadataType.Double or MetadataType.String;

    private static OpCode Widen(OpCode op) => op.Code switch
    {
        Code.Br_S => OpCodes.Br, Code.Brfalse_S => OpCodes.Brfalse, Code.Brtrue_S => OpCodes.Brtrue,
        Code.Beq_S => OpCodes.Beq, Code.Bge_S => OpCodes.Bge, Code.Bgt_S => OpCodes.Bgt,
        Code.Ble_S => OpCodes.Ble, Code.Blt_S => OpCodes.Blt, Code.Bne_Un_S => OpCodes.Bne_Un,
        Code.Bge_Un_S => OpCodes.Bge_Un, Code.Bgt_Un_S => OpCodes.Bgt_Un,
        Code.Ble_Un_S => OpCodes.Ble_Un, Code.Blt_Un_S => OpCodes.Blt_Un, Code.Leave_S => OpCodes.Leave,
        _ => op,
    };
}
