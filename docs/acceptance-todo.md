# Release acceptance ledger

The indexed and native paths have independent gates. A managed-only run is not evidence for an rr claim.

- [x] Staged capture with real Debug DLL/portable PDB, primitive locals, recursive caller stacks and short-write tests. `scripts/test.sh`.
- [x] Indexed seek, reverse, conditions, source remapping, trace values and full-history breakpoint density. `tests/test_dap.py` and extension tests.
- [x] Repository-local build and test entry points with a reproducible sample, packaged adapters and offline report.
- [x] Real VS Code 1.109.5 Linux extension-host session under Xvfb (twice): install VSIX in a fresh profile, launch packaged indexed adapter, bind a line breakpoint, query hits 2 and 4, and verify stop sequence 1 → 2 → 5 → 4 → 3 with continue, seek, reverse and step-back. See `vscode-extension/rr-dotnet/tests/host/`. This tests the indexed session, not native rr.
- [x] Audit native startup syntax, parser and event semantics against upstream rr 5.9. Real GDB 16.3 exercised against a modeled remote; see `docs/rr-5.9-transport.md`. This is distinct from real rr hardware validation.
- [ ] Run `scripts/smoke.sh` on a compatible Linux x86-64 host with working rr/perf. Verify correlation, managed stacks and native replay. The unprivileged command containers on NAS and OVH cannot access hardware counters.
- [ ] Validate native reverse breakpoint hits on hardware with `tools/RrClrmdProbe --verify-breakpoint`. Verify native stepping across JIT and runtime transitions and measure actual rr capture overhead there.
- [x] Patched Passenger GUI: a real indexed debug session stepped forward and backward, with the editor and stack following. The pinned full solution builds without diagnostic suppressions. [Acceptance details](../integrations/passenger/GUI-ACCEPTANCE.md).
- [ ] Exercise the three packaged VS engines on Windows Visual Studio 2022. Local package/stdio tests cannot exercise Windows VSIXInstaller or the Windows GUI.
- [ ] Exercise the Rider timeline dialog and reverse navigation in an activated, consented Rider profile. Rider 2025.2.4 loaded both plugins, but the disposable GUI run stopped at the user agreement. [Acceptance details](../integrations/rider/acceptance/gui-2025.2.4.md).
- [x] Dedicated indexed timeline UIs in all four integrations. Passenger's GUI test filtered and paged hits, inspected breakpoint density, and sought from its timeline to the selected source/locals. Visual Studio uses the active debugger session for its tool window; installation/UI remain inside the Windows gate above.

**Scope limits:** live CLRMD offers frame/root inspection and lazy object/array expansion (tested with a real Linux child), not arbitrary C# expression evaluation, variable mutation or complete logical async stacks. These are not claimed features.

No marketplace publishing, merge, elevated host permissions or kernel configuration changes are needed for the offline tests.
