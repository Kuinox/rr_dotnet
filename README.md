# rr .NET replay workbench

Record a .NET run on Linux, then debug it in either direction. The **indexed history** answers “when did this line run, and what was `input` each time?” without restarting the app. The **live adapter** opens the underlying rr trace for instruction-level replay and CLRMD inspection. A history hit is not an rr event; the index records the link between them.

## Try it on the sample

Requirements: Linux x86-64, the .NET 10 SDK from `global.json`, Python 3.9+ with SQLite, and a working rr installation for native recording/replay. GDB is required for live debugging. Start with a framework-dependent, unsigned Debug build and matching sidecar portable PDBs. Test `rr record /bin/true` and `rr replay -a` on your replay host first: some CPUs, VMs and container security policies do not expose the counters rr needs. Nothing here changes kernel settings.

```sh
scripts/build.sh
dotnet build samples/RrSample -c Debug
cli/rr-dotnet record --out /tmp/rrsample \
  samples/RrSample/bin/Debug/net10.0/RrSample.dll demo

# Every call at the ComputeScore return, with its captured values
cli/rr-dotnet query /tmp/rrsample/history.sqlite \
  --file "$PWD/samples/RrSample/Program.cs" --line 44 --variable input

# Interactive, offline timeline; no IDE installation needed
cli/rr-dotnet report /tmp/rrsample/history.sqlite --out /tmp/sample.html
```

Open `/tmp/sample.html` and select `Program.cs:44` and `input`. The four hits show `3 → 5 → 8 → 13`; selecting a hit shows the other locals at that instant. The time axis is **execution order**, not elapsed seconds. HTML exports contain up to 5,000 hits by default (`--after` and `--limit` choose a slice); the IDE queries the full index.

**No working rr?** Add `--managed-only` before `--out`. The same source history, breakpoints and time-series tools work, but the bundle has **no** native replay and `event` is null. This mode is explicit; a failed rr run never silently falls back to it. Use a new output directory for each capture.

## Read-only containers and remote replay

Set `record --single-writable-dir --out /captures/run-01` to stage, instrument and store scratch/history under a new bundle on your writable volume, without writing to the application or installation. See the [read-only container recipe](docs/container-capture.md), including rr permissions and app-specific paths. Keep the volume when the app exits.

For remote debugging, run the adapter beside the trace over authenticated stdio. VS Code supports `remote` launch settings for SSH, `docker exec`, and `kubectl exec`; other DAP clients can use `cli/rr-dotnet remote`. Both history and native sessions use target-visible paths, not local machine paths. See [remote replay and source mapping](docs/remote-replay.md).

## In the debugger

[VS Code instructions](vscode-extension/rr-dotnet/README.md) · [Rider](integrations/rider/README.md) · [Visual Studio](integrations/visual-studio/README.md) · [Passenger](integrations/passenger/README.md)

Example VS Code `launch.json` entry after installing the extension:

```json
{
  "name": "Explore captured .NET history",
  "type": "rr-dotnet",
  "request": "launch",
  "history": "/tmp/rrsample/history.sqlite",
  "openTimeline": true
}
```

1. Set a source breakpoint at the `return fibonacci + checksum` line. Continue to it, inspect the locals, then reverse-continue from a later hit. Indexed logpoints interpolate recorded names such as `score for {input}`; they do not modify or re-execute the app. [Conditions and hit counts](docs/history-breakpoints.md).
2. In VS Code, use **rr .NET: Open Timeline**. Switch the overview to breakpoint locations to find hits across the recording, click a bin to browse it, filter by a variable or source location, and seek to a hit. Use [sourceFileMap](docs/history-source-paths.md) when exploring an index from a different checkout.
3. For a correlated capture on a compatible Linux host, open a hit in live rr from the timeline, or run `cli/rr-dotnet replay /tmp/rrsample --hit ID`. For an existing raw rr trace, launch with `"trace":"/absolute/trace","event":"5000"` instead of `history`, choosing an event from that trace. A raw, uninstrumented trace does **not** magically contain the source-value index.

The VS Code extension includes separate packaged adapters. Other DAP clients can start `/absolute/checkout/cli/rr-dotnet dap` over stdio; on Windows use `python` plus the script path and `dap`. Live rr must run on Linux. See each IDE guide for exact versions, installation, supported UI and remote paths; they do not all implement the VS Code timeline panel.

## Recording options and limits

- Stage and instrument the entry DLL, leaving the original build untouched. Use repeatable `--module Library.dll` for adjacent libraries and `--method ComputeScore` to restrict probes to matching method names. Options go **before** the application DLL; following words are application arguments. No instrumentation of the entire framework, AOT images or signed applications. Use this for a test workload, not production.
- Probes sample **before** a visible PDB sequence point, not after every assignment. Optimizations, generated state machines, async hoisting and unsupported slots affect what is visible. Bindings are recorded display values, not a mutable heap; evaluation is by captured name, not arbitrary C#. Variable names alone are not unique across methods: narrow the trace by file/line.
- `--stacks` also captures physical caller frames and enables depth-based next/step-out on the selected thread; it costs substantially more. Without it only the probed frame is available. Caller locals and logical async ancestry are not reconstructed. [Instrumentation details](src/RrDotNet.Instrument/README.md).
- rr recording uses `rr record -n`: each complete record is one Linux `write` to a reserved descriptor, **198**. Indexing streams `rr dump`, joining record order, byte lengths and native TIDs to successful write-exit events. A mismatch fails indexing rather than guessing positions. An rr event points at the **recorder write**, inside the probe, not necessarily the original source instruction. Keep the trace, staged binaries, runtime, PDBs, matching source and `hits.jsonl` together. Scope: single instrumented process; no child-process aggregation or mixing captures.
- Live source breakpoints depend on matching binaries/PDBs and available JIT code at the current stop. Binding can be pending. CLRMD inspection is read-only and requires the matching Linux runtime/DAC; stepping, reverse and pause depend on rr/GDB. Not a replacement for the full .NET expression evaluator or a production-certified debugger.
- **Privacy:** local values, strings, file paths, and possibly credentials are persisted; raw rr traces can contain much more. The CLI creates a private bundle. Do not publish a real application bundle or exported report without reviewing it.

## Performance and verification

Use `cli/rr-dotnet doctor` to inspect the local toolchain, or `cli/rr-dotnet doctor --probe-rr` to actually record and replay a disposable `/bin/true` trace without changing host settings. The [hardware acceptance guide](docs/hardware-acceptance.md) also exercises a real reverse source breakpoint. See the [acceptance ledger](docs/acceptance-todo.md) for the distinction between fixture, IDE-host and hardware coverage.

The index has keyed lookups for hit ID, source line, thread and variable name; timeline pages use an exclusive ID cursor, not `OFFSET`. Caller stacks are interned. `scripts/bench-history.py` measures the index separately from capture: on the development container, a synthetic 100,000-hit run built in 2.16 s, with warm median seeks of 0.024 ms and 100-row source queries of 0.366 ms. These are SQLite measurements, **not** IDE latency or rr recording overhead. Probing every sequence point and unbuffered rr can be expensive; start with `--method` on hot programs.

```sh
scripts/test.sh                 # managed capture + protocol, symbol, transport and extension tests
scripts/smoke.sh                # separate hardware acceptance test: REAL rr record, correlate, replay
scripts/bench-history.py --hits 100000
```

The managed capture-to-DAP workflow was exercised on the sample. Transport fixtures are not native replay tests: this development sandbox denied `perf_event_open`, so a passing real-hardware `scripts/smoke.sh` is still required before relying on native replay. For glibc/Zen compatibility notes specific to the original workstation and the CLRMD experiment, see [the prototype notes](docs/prototype.md).
