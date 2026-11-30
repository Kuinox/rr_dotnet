# Replay workbench verification log

The deliverable is on `replay-workbench` ([PR #1](https://github.com/Kuinox/rr_dotnet/pull/1)); it has not been merged or published to a marketplace.

| Gate | Evidence |
|---|---|
| Managed capture | End-to-end CLI capture of `RrSample`, index, DAP, exact seek and observed values. Tested one marker write per completed hit, short writes, method filtering, caller stacks and source navigation. |
| VS Code | Packaged VSIX installed into clean VS Code 1.109.5 profiles on Linux. Actual extension-host breakpoint, timeline paging, seek, reverse continue and step-back passed twice. |
| Rider | Plugin built against Rider 2025.2.4 + LSP4IJ 0.30.1. Packaged timeline interface sent overview/page/seek to a real indexed adapter. |
| VS 2022 | Three engine registrations: two SSH modes and a Windows-local indexed adapter. Manifest, package and indexed stdio tests passed. Windows GUI not exercised. |
| Passenger | Source integration targets Zaneris/passenger `97bfff04`, not a generic stock-IDE extension. Patched launcher compiled and drove actual indexed forward/reverse requests. |
| Live inspection | Real Linux .NET child: resolved and round-tripped a portable PDB sequence point, and expanded object/array/string/null/cyclic GC-root graphs. Transport covers real GDB 16.3 with a modeled remote, not a real rr trace. |
| Native replay | Outstanding: run the [hardware gate](docs/hardware-acceptance.md) on a permitted x86-64 rr host. Available command containers deny the necessary perf-event access. |

The [acceptance ledger](docs/acceptance-todo.md) tracks remaining coverage. No kernel or host security settings were changed.
