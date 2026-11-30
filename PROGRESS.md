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

Follow-up: the installed VS Code recording command now captures a managed-only DLL and opens its values automatically (confirmed in a real editor session). The Passenger GUI performed forward/reverse `Program.cs:3 → :5 → :3`; its pinned full solution now builds without suppressions. Rider loaded the plugin in a fresh GUI profile; testing stopped at the Rider user agreement without accepting it. An eight-pair [capture benchmark](scripts/perf/README.md) measured 344 versus 5,314 managed bytes per hit in the tested hot loop. This is not a native rr speed claim.

### Acceptance steps requiring another environment or user consent

1. **Native rr** — on a permitted Linux x86-64 replay host, run `cli/rr-dotnet doctor --probe-rr`, then `scripts/smoke.sh` and the reverse breakpoint command in [hardware acceptance](docs/hardware-acceptance.md). Success requires an actual managed rr recording, correlated event, stack, and reverse breakpoint hit; a successful index-only run does not count.
2. **Rider GUI** — in an already-consented Rider 2025.2.x profile install LSP4IJ 0.30.1 and the Rider plugin ZIP. Follow the [Rider launch instructions](integrations/rider/README.md), open `history.sqlite`, open **rr .NET: Indexed Timeline**, seek to a later hit, reverse, and verify the source line and local value. The disposable Rider GUI loaded both plugins but stopped at the user agreement. No agreement was accepted on the user's behalf.
3. **Windows Visual Studio 2022** — install the Visual Studio VSIX, follow its [three launch examples](integrations/visual-studio/README.md), verify the local Python history engine first, then the remote history and live rr engines via SSH. Confirm an actual stopped frame and locals in each applicable mode, then disconnect. Windows VS and VSIXInstaller are not available in the Linux command environments.

These are unexecuted acceptance gates, not successful tests. Dedicated timelines now exist in all four integrations. In the Passenger GUI, combined filters returned 40 hits; seeking hit 16 updated the editor to Worker.cs:4 with alpha=8 and beta=9. The Visual Studio tool window queries the active indexed debugger session; its SDK build and Linux protocol tests passed, but its Windows GUI remains unverified.

The [acceptance ledger](docs/acceptance-todo.md) tracks remaining coverage. No kernel or host security settings were changed.
