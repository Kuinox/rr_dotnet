# rr .NET for VS Code

**Windows with WSL2:** see the [WSL2 quick start](WSL2.md) for recording in a WSL window or connecting a Windows-local window to a distro.

Use **rr .NET: Open Indexed History** to select a recording's `history.sqlite` and open its timeline. Use **rr .NET: Open Timeline** to return to the timeline for the active `rr-dotnet` debug session. The indexed backend reads captured hits; it does not run a native replay. 

## Record an application

On a trusted Linux workspace host, build a framework-dependent Debug application with a portable PDB, then run **rr .NET: Record .NET history…**. Select the application DLL, enter a **new** output directory outside the build folder, and select a capture mode. **Record with rr** (listed first on ordinary Linux; managed-only is listed first under WSL) captures native replay and source history on supported x86-64 Linux hosts. **Record managed history only** explicitly skips rr. Neither mode modifies the selected build; both execute a staged copy of your application with its normal filesystem and network access. The workspace folder is its working directory.

The **rr .NET Recording** output channel shows the application and CLI diagnostics. Cancel from the progress notification to stop the process group. A failure or cancellation retains any partial output for diagnosis and does not open a debug session. On success the new history opens with its timeline. For application arguments, instrumentation filters, or additional assemblies, use the repository CLI.

For a hit with a recorded rr event, choose **Open this hit in live rr** to start an independent native debug session using the `rr/` trace directory next to `history.sqlite`. With `remote` configured, the new session reuses the same target and opens the trace there: the replay target must support Linux rr, but the workspace extension host need not run Linux. Without `remote`, native replay requires a Linux workspace host. Managed-only captures have no native rr event. **Seek to event** instead moves the indexed session, without starting native replay.

For native replay without an index, use a launch configuration in `.vscode/launch.json`:

```json
{
  "name": "Replay sample",
  "type": "rr-dotnet",
  "request": "launch",
  "trace": "${workspaceFolder}/recording/rr",
  "event": "5000"
}
```

For indexed history replace `trace` and `event` with `"history": "${workspaceFolder}/recording/history.sqlite"`. Add `"openTimeline": true` to open the timeline at the first stop. Paths are on the **workspace extension host** (e.g. inside WSL or SSH), not necessarily the desktop. Use a trusted workspace.

## Replay on a remote target

Use a **trusted workspace** and a recording you trust. Add one of the entries below to `configurations` in `.vscode/launch.json`, select it in **Run and Debug**, and press F5. Both `launch` and `attach` start a replay adapter beside the capture; neither attaches to an unrecorded process. The transport uses stdio and does not open a debugger port.

**SSH — inspect an index on a replay host:**

```json
{
  "name": "Inspect build capture", "type": "rr-dotnet", "request": "launch",
  "remote": { "transport": "ssh", "target": "replay-host" },
  "history": "/captures/build-42/history.sqlite", "openTimeline": true,
  "sourceFileMap": { "/build/src": "${workspaceFolder}" }
}
```

**Docker — replay a native trace in a running container:**

```json
{
  "name": "Replay container trace", "type": "rr-dotnet", "request": "attach",
  "remote": { "transport": "docker", "target": "replay-worker" },
  "trace": "/captures/build-42/rr", "event": "5000"
}
```

**Kubernetes — inspect a read-only capture with writable scratch space:**

```json
{
  "name": "Inspect pod capture", "type": "rr-dotnet", "request": "launch",
  "remote": {
    "transport": "kubectl", "target": "api-replay", "namespace": "debug", "container": "app",
    "cli": "/opt/rr-dotnet/cli/rr-dotnet", "workDir": "/scratch"
  },
  "history": "/captures/build-42/history.sqlite", "openTimeline": true
}
```

Install Python 3 and the chosen transport client on the **workspace extension host**. The VSIX does not upload the CLI, capture, or binaries. Install the replay distribution (`cli/` and `dist/` together) on the **target**; `remote.cli` defaults to `/opt/rr-dotnet/cli/rr-dotnet`. Use an absolute target executable path if it is elsewhere. Provide exactly one of `history` (database file) or `trace` (rr directory), using a path visible **on the target**, not a desktop file picker or a local `${workspaceFolder}` path. `sourceFileMap` maps recorded source prefixes to your workspace; it does not copy sources. Optional `remote.workDir` is an existing writable, absolute target directory for private session scratch, not the capture path. Indexed inspection needs Python 3.9+ there; native replay also needs the compatible Linux rr environment described below, with access to binaries and the matching DAC.

- **SSH:** Set `target` to a host alias. Configure user, port and identity in the workspace host's SSH config; verify the host key and noninteractive key authentication before starting. No password prompt, agent forwarding, or interactive shell is available. Login banners must not write to stdout.
- **Docker:** Set `target` to a running container's name or ID. The workspace host's Docker context and credentials must allow `docker exec`.
- **kubectl:** Set `target` to a running pod name. Use existing kubeconfig credentials and context with permission for pod exec. `namespace` and `container` are optional and apply only to `kubectl`.

There is no arbitrary `command` or shell-arguments field. Grant exec access only to trusted users and targets. Remote replay does not change where **Record .NET history…** runs; capture on the target separately.

## Build and install

From this directory in a full checkout, with Node 22+, npm, Python 3.9+, and the repository's .NET 10 SDK on PATH:

```sh
npm test
npm run package
python3 scripts/check-vsix.py rr-dotnet-0.1.0.vsix
code --install-extension rr-dotnet-0.1.0.vsix
```

The packaging command uses a pinned VS Code packaging tool (npm registry access on first use). Its prepublish step packages the recording CLI, the framework-dependent Release instrumenter and recorder, publishes the framework-dependent Release adapter with its runtime dependencies, and builds the indexed adapter from `cli/rrhistory`, with `rrhistory.dap.main()` as the archive entry point. Neither a repository-relative shell script nor a Debug build is used when debugging. Run `npm run vscode:prepublish` before launching the extension from source. The archive smoke test checks payloads and sends an initialize request to the packaged history adapter in a fresh directory.

### Test the installed debugger in VS Code

After packaging, run the integration suite against a Linux desktop VS Code installation (set `VSCODE` to the extracted distribution root):

```sh
xvfb-run -a python3 tests/host/run.py --code "$VSCODE/bin/code" --electron "$VSCODE/code"
```

On a graphical desktop omit `xvfb-run -a`. For an isolated test container without a Chromium sandbox, append `--no-sandbox`. The runner uses a temporary profile, installs the VSIX into an empty extensions directory, and launches a separate test driver inside the real extension host. It verifies a source breakpoint, filtered timeline pagination and values, forward continue, seek, reverse continue, step back, and the resulting stack line. The suite also builds and records a managed-only Debug sample using the installed extension. Set `dotnet` on PATH for the .NET 10 SDK; rr is not required for that mode.

Indexed debugging requires `python3` on the extension host. Native replay needs a compatible Linux rr environment, `rr`, `gdb`, the .NET 10 runtime (`dotnet`), and access to the trace's binaries and matching DAC. Recording needs Python 3.9+, the .NET 10 runtime and the runtime targeted by the application. The VSIX includes the recording instrumenter but does not install system tools.
