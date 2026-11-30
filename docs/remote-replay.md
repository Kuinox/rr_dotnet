# Replay a capture on another machine or inside a container

**Record there; drive the debugger here.** The adapter runs beside the data. DAP requests, events and selected values cross an authenticated stdio channel. No listening debugger socket, SSH server inside the app container, or inbound workload port is required for `docker exec` or `kubectl exec`. The target container must be running. A recording on a persistent volume can instead be opened later from a dedicated replay container.

## Deployment

Install the prebuilt `cli/` and `dist/` directories together, for example under `/opt/rr-dotnet`. The target needs Python 3.9+ for the indexed adapter; .NET 10, GDB, rr, matching runtime/DAC, binaries and rr-compatible hardware are required for live replay. For a read-only root filesystem, give the recorder a writable mount (see [single-directory capture](container-capture.md)). For replay, `--work-dir` names an existing writable directory on the target; the adapter creates private session scratch underneath it. The indexed history itself need only be readable. Keep the application binaries on the replay host. Copying just `history.sqlite` suffices for **indexed** replay, not native rr. Use `sourceFileMap` for recorded vs local source paths; it does not transfer binaries or source.

## VS Code: local editor, remote adapter

Example launch entry (in `.vscode/launch.json` in a trusted workspace):

```json
{
  "type": "rr-dotnet", "request": "launch", "name": "Replay API pod",
  "remote": {"transport": "kubectl", "target": "api-replay", "namespace": "debug", "container": "app", "workDir": "/captures"},
  "history": "/captures/run-001/history.sqlite", "openTimeline": true,
  "sourceFileMap": {"/build/api": "${workspaceFolder}"}
}
```

For a native session replace `history` with `trace` and `event` from that trace. Remote paths are **not** local paths. A privileged native debugger should only be used on trusted captures. Native ptrace/perf permissions are a separate question from permission to start a DAP session.

## Any stdio DAP client

Point the client at one of these commands, then send an ordinary `launch` with remote `history` **or** `trace`. Don't run these expecting an interactive shell. Verbose login banners on stdout will corrupt the binary-framed DAP stream; diagnostics belong on stderr.

```sh
cli/rr-dotnet remote --transport ssh --target replay-host --work-dir /captures
cli/rr-dotnet remote --transport docker --target api-replay --work-dir /captures
cli/rr-dotnet remote --transport kubectl --target api-replay --namespace debug --container app --work-dir /captures
```

`--cli` changes the absolute target CLI path. SSH accepts a **host alias**; put user, port, identity and optional jump host in your local SSH config. Verify and install the host key before launch. The transport disables interactive authentication, agent forwarding and PTY allocation. Docker and kubectl use the caller's configured context and existing credentials. Only grant exec access where intended: container exec is much broader than read-only history access. To avoid granting container exec, mount the capture in a separate authorized replay host or copy the index.

These transports start a **replay session**; they do not attach to an already-running unrecorded application or copy captures. To record remotely, invoke `rr-dotnet record` as the app's entry point or a job on the target. Stop or retain that job/container as appropriate once capture finishes.
