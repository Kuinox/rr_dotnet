# VS Code on Windows with WSL2

## Recommended: do everything inside a WSL window

1. In Windows PowerShell run `wsl --list --verbose`. Pick an installed distribution with **VERSION 2**. The debugger does not install or convert distributions.
2. Install Microsoft's **WSL** extension in Windows VS Code. In a terminal inside the distro, open your project with `code .`, or run **WSL: Reopen Folder in WSL** in VS Code. Check that the lower-left indicator shows `WSL: <your distro>`.
3. Use **Extensions: Install from VSIX…** for **rr .NET Debugger** in that window. In Extensions, confirm it is installed in **WSL: <your distro>**, not just **Local**. The Linux extension host runs the packaged recorder and adapter; no separate adapter installation is needed for this route.
4. Install Python 3.9+ with sqlite3 and the .NET 10 SDK **in WSL**. In the WSL terminal, build a framework-dependent Debug application with its portable PDB, e.g. `dotnet build samples/RrSample -c Debug`. Prefer the Linux filesystem (`~/src` and `~/captures`) for performance; the recording output must be a **new directory** outside the app build output.
5. In a trusted workspace run **rr .NET: Record .NET history…**, choose the built DLL and a new output directory, then **managed-only** mode. Open the timeline, set a breakpoint, continue and reverse. To reopen an existing capture, use **rr .NET: Open indexed history…** and choose `history.sqlite`.

This records a **Linux .NET process running under WSL**, not a Windows process. Managed-only history provides source/value history and does not require `perf_event_open`, GDB, or native rr replay. If you have a compatible WSL kernel, CPU/PMU and permissions, install rr/GDB in the distro and run `cli/rr-dotnet doctor --probe-rr` there before choosing native rr recording. Being on WSL2 alone is not proof that rr works. There is no silent fallback to a different recording mode.

## Alternative: Windows-local VS Code window, adapter in WSL

For an existing recording, install the VSIX in the **local Windows extension host**, with a trusted workspace. Install the repository CLI on the Linux side (e.g. at `/opt/rr-dotnet/cli/rr-dotnet`, executable with its `rrhistory/` package beside it). For indexed replay that target only needs Linux Python and SQLite. For native replay also build/install the live adapter in the matching `dist/` layout and verify rr/GDB there. Example `.vscode/launch.json` entry:

```json
{
  "name": "Explore WSL history",
  "type": "rr-dotnet",
  "request": "launch",
  "remote": {"transport": "wsl", "target": "Ubuntu", "cli": "/opt/rr-dotnet/cli/rr-dotnet"},
  "history": "/home/me/captures/run-01/history.sqlite",
  "sourceFileMap": {"/home/me/src/Demo": "${workspaceFolder}"},
  "openTimeline": true
}
```

Use the distro name from `wsl --list --verbose`, and **Linux absolute paths** for `history`, `trace`, `remote.cli`, and optional existing `remote.workDir`. `sourceFileMap` maps the path **as recorded in the PDB** to the matching checkout open on Windows. The bridge invokes `wsl.exe --distribution … --exec … dap` directly: no shell, SSH server, Windows Python or network port. Don't set `remote.transport: wsl` inside a WSL window—there the adapter already runs on Linux. For recording use the WSL window workflow above.
