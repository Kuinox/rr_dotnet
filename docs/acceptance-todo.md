# Release acceptance ledger

The indexed and native paths have independent gates. A managed-only run is not evidence for an rr claim.

- [x] Staged capture with real Debug DLL/portable PDB, primitive locals, recursive caller stacks and short-write tests. `scripts/test.sh`.
- [x] Indexed seek, reverse, conditions, source remapping, trace values and full-history breakpoint density. `tests/test_dap.py` and extension tests.
- [x] Repository-local build and test entry points with a reproducible sample, packaged adapters and offline report.
- [ ] Real VS Code extension-host session: load extension, launch indexed adapter, bind a source breakpoint, navigate selected hits/values, reverse, disconnect. Data/protocol-only unit tests do not cover this.
- [ ] Confirm native startup syntax, parser and event semantics against upstream rr, with captured-format regression cases.
- [ ] Run `scripts/smoke.sh` on a compatible Linux x86-64 host with working rr/perf. Verify correlation, managed stacks and native replay. The unprivileged command containers on NAS and OVH cannot access hardware counters.
- [ ] Validate native reverse breakpoint hits on hardware with `tools/RrClrmdProbe --verify-breakpoint`. Verify native stepping across JIT and runtime transitions and measure actual rr capture overhead there.
- [ ] Install and debug through both VS engines on supported Windows Visual Studio. Local package/stdio tests cannot exercise the Windows GUI. Run Rider/LSP4IJ plugin in the IDE and verify reverse UI; not merely Java compilation. Validate patched Passenger's GUI once the pinned full IDE restores/builds. Passenger currently requires a source patch.
- [ ] Feature parity: VS Code is the only native IDE timeline panel. Live CLRMD offers frame/root inspection, not full C# expression evaluation, variable mutation or complete logical async stacks. Do not advertise these as implemented.

No marketplace publishing, merge, elevated host permissions or kernel configuration changes are needed for the offline tests.
