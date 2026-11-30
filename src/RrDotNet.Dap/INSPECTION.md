# Raw rr stop inspection

Open a managed frame in the DAP Variables view and expand **GC roots (not named locals)**. Roots are references reported by the CLR garbage collector for that frame at the current stop; they are not the variables declared in the C# source. A frame can legitimately have no roots. The adapter does not infer local names or read dead/optimized-away locals.

The stack and scope requests do not inspect the object graph. Opening the scope asks the DAC for the frame's roots (up to 256); expanding a reference reads that object's instance fields or array elements. Strings are escaped previews of up to 256 UTF-16 code units. Reference arrays, nested objects, primitive fields and primitive array elements are supported. Nonprimitive inline value types show a type/address summary rather than fabricated fields. Array indices are flat, zero-based storage offsets, not multidimensional subscripts. Unreadable slots are distinct from `null`.

Expansion is read-only: no managed getters, target `ToString`, function evaluation, or assignments. Repeated references (including cycles) share one handle within the current stop. Handles are invalid after seek, resume, or disconnect. Array expansion reports `indexedVariables`; use DAP `variables` with `start` and `count` to page. One request reads at most 128 children of an object/array, even if the client omits `count`.

Linux ptrace smoke test (the test attaches only to its own managed child; no rr trace required):

```sh
dotnet run --project tools/RrClrmdProbe/tests/ObjectInspection -p:NuGetAudit=false
```
