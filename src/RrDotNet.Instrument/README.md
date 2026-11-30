# Opt-in sequence-point history

`RrDotNet.Instrument` uses Mono.Cecil to rewrite an **offline copy** of a managed .NET 10 assembly and its matching sidecar portable PDB. Nothing hooks into regular builds, the unmodified app or rr replay. Build a Debug app for the best local names and coverage.

```sh
dotnet build samples/RrSample -c Debug
dotnet build src/RrDotNet.Instrument -c Release
app=samples/RrSample/bin/Debug/net10.0
stage=$(mktemp -d)
cp -a "$app/." "$stage/"
dotnet src/RrDotNet.Instrument/bin/Release/net10.0/RrDotNet.Instrument.dll \
    "$app/RrSample.dll" "$stage/RrSample.dll"
# Single-process capture. Use a new file per recording; the recorder opens for append.
rr record --env=RR_DOTNET_HISTORY="$stage/hits.jsonl" dotnet "$stage/RrSample.dll" manual-run
```

The CLI preserves the assembly filename, rewrites its sidecar PDB, copies `RrDotNet.Recorder.dll`, and adds the recorder to matching staged `.deps.json` manifests. Copy the *entire* app directory before rewriting; don't run the original app with only its PDB swapped. To instrument multiple app-local modules, repeat for each input and its staged counterpart. For custom load contexts/plugin hosts, the host must make the recorder resolvable. Keep the staged files and symbols with the trace. Rebuild/reinstrument after source changes. Rejects already instrumented input, strong-named, Authenticode-signed, multimodule, mixed-mode and ReadyToRun assemblies. Single-file, embedded/classic PDB, trimmed/AOT and framework rewriting are not supported.

## Instrument only selected methods

For smaller captures, append one or more `--method <substring>` options **after** the input and output DLL paths, e.g. `--method 'ComputeScore' --method 'Fibonacci'`. Each is a literal, case-sensitive ordinal substring of the Cecil `MethodDefinition.FullName` (the same signature as the `method` field). Filters are ORed: matching two filters does not instrument a method twice. Nonmatching methods run normally without probes. Overloads or compiler-generated methods can also match; include the declaring type or parameter signature for a narrower selection. The CLI errors without writing output if the selection contains no visible sequence points. With no filters, it instruments all eligible methods as before.

## Records

A probe executes **before** each executed, non-hidden PDB sequence point (not once per distinct source line). Loops and recursion produce repeated records; stepped-over calls are recorded too if instrumented. A record looks like:

```json
{"file":"/src/Test.cs","line":18,"method":"System.Int32 Test::Sum(System.Int32)","thread":1,"osThread":2714,"values":{"n":"4","sum":"3"},"ilOffset":12}
```

`file` and `line` come directly from the PDB (including `#line`); `method` is the Cecil full method signature and `ilOffset` is the **original**, pre-rewrite IL offset. `thread` is `Environment.CurrentManagedThreadId`; `osThread` is the Linux TID (`gettid`) of the writer. Values are strings, invariantly formatted. Null string references display as `"null"`, indistinguishable from a literal `"null"` in this display-oriented format. Records are deterministic given the same probe inputs and TID; run-to-run paths, scheduler interleaving, values and TIDs can differ. No timestamp or guessed rr event number is attached.

On first probe use, the recorder checks `RR_DOTNET_HISTORY`. If unset/empty it stays disabled. On Linux it opens the path and atomically claims **descriptor 198** with close-on-exec, using `F_DUPFD_CLOEXEC` rather than racing a free-fd check against `dup2`. An occupied fd is never replaced: capture reports the conflict and exits with status 74. The application and its libraries must not close or reassign the recorder's descriptor. Each record, including its final LF, is serialized to UTF-8 in memory under a process-local lock and sent by **one libc `write(198, ptr, byteCount)`**, not a stream writer, `writev`, or separate newline syscall. Match writes to JSONL lines in order using `osThread` and byte length including LF. Reject a mismatch. Use an ordinary local file with sufficient free space. A partial or failed record write emits a diagnostic on stderr and immediately terminates the process with status 74 (no retry or managed shutdown hooks). Discard that capture: even an incomplete trailing line may already be on disk. An inaccessible path or serialization failure disables the recorder. The recorder writes at record time; replay does not need to regenerate the file.

## Optional caller stacks

Set `RR_DOTNET_STACKS=1` in the recorded process environment, alongside `RR_DOTNET_HISTORY`, to enable `StackTrace(true)` **at every hit**. Otherwise there is no stack walk, symbol lookup, or `callers` field. Caller frames are nearest first, excluding the probed method and the recorder; e.g. `"callers":[{"method":"System.Void Test::Main()","file":"/src/Test.cs","line":25}]`. An empty array means there were no managed callers. Unknown source is `file:null,line:0`; no synthetic method or location is inserted. If the probed frame cannot be verified the record omits `callers` (unknown, not empty). `callersTruncated:true` means more than 128 managed callers, or an unresolved physical frame beyond the reported prefix. Recursive frames are preserved.

Woven methods and recorder entry points are marked non-inlineable. Caller names for woven methods match their top-frame signatures. These are **physical managed stacks**, not logical async stacks: `MoveNext`, continuation and thread-pool frames may appear, and callers before an `await`, tail calls, inlined uninstrumented code, and native frames may be absent. Portable PDBs must remain available for source locations. Stack walking, symbol lookup, and longer JSONL records can substantially increase execution time and recording size; use only when caller history is needed.

## Capture limits

* Supported signature types are bool, char, signed/unsigned integers (including native integers), float, double and string. Decimal, enums, structs and generic parameters are not treated as primitives. For duplicate names the innermost lexical slot takes precedence over outer scopes and arguments. The recorder snapshots named scalar arguments and named, non-debugger-hidden local slots within the PDB lexical scope. It does not call application getters, dereference pointers/byrefs, walk objects, capture `this`, or reconstruct hoisted state machine/closure fields. Unsupported or unavailable values are omitted, **not** a reason to omit the hit.
* `.locals init` gives CLR-defined zero/null defaults, not language-level definite assignment. A snapshot before an initializer executes can show that default (or the prior contents of a reused slot). Where the IL does **not** request initialized locals, locals are conservatively omitted for the entire method; normal supported arguments remain available. Optimized-away variables, constants, unnamed slots and hidden sequence points cannot be recovered this way.
* Use on trusted debug assemblies. The probes allocate, box scalars, call managed code and synchronize, changing JIT decisions, scheduling, GC, file size and timings. Turning off the environment variable suppresses output but doesn't remove the injected IL. Keep histories private: source paths and string values can contain secrets.

## Test

```sh
python3 tests/RrDotNet.Instrument.Tests/test_instrument.py -v
```

Requires the SDK selected by `global.json`. Linux with `strace` and permission to trace child processes also checks the actual syscall buffers, counts and return lengths against the history file.
