# rr .NET replay in Visual Studio 2022 (Windows x64)

This registration-only VSIX installs two named engines using Visual Studio's **Debug Adapter Host**. Both launch Windows OpenSSH as their stdio adapter, but each runs a fixed Linux command:

| VS engine | Command on Linux | Launch sample |
|---|---|---|
| rr .NET indexed history | `/opt/rr-dotnet/cli/rr-dotnet dap` | `launch.indexed.json` |
| rr .NET live replay | `dotnet /opt/rr-dotnet/dist/RrDotNet.Dap/RrDotNet.Dap.dll` | `launch.live.json` |

Live replay starts the DLL directly; it does not use the CLI router. DAP frames pass through untouched. No VS Code extension, TCP listener, trace copying, or debugger implementation on Windows is required.

## Prepare the Linux replay machine

Place a checkout at `/opt/rr-dotnet` (or edit the absolute path in `Replay.pkgdef` before packaging). For **indexed history**, the remote host needs Python 3.9+ and a readable `history.sqlite` with recorded hits; rr, GDB and .NET are not needed. For **live replay**, additionally run `scripts/build.sh` in that checkout, make `dotnet`, rr and GDB available to noninteractive sessions, and verify `rr replay` works on the trace with a compatible runtime and DAC. The SSH shell's noninteractive startup must not print to stdout.

## Prepare the Windows machine

Install the Windows OpenSSH client. Configure `%USERPROFILE%\.ssh\config`, e.g.:

```sshconfig
Host rr-dotnet-replay
    HostName replay.example.net
    User replay
    IdentityFile ~/.ssh/id_ed25519
```

Connect once, verifying the host key's fingerprint independently. Then from PowerShell check that the following succeeds without prompting and produces **no stdout**:

```powershell
& C:\Windows\System32\OpenSSH\ssh.exe -T -o BatchMode=yes -o StrictHostKeyChecking=yes rr-dotnet-replay 'test -x /opt/rr-dotnet/cli/rr-dotnet && /opt/rr-dotnet/cli/rr-dotnet dap --help >/dev/null'
$LASTEXITCODE  # expect 0
```

For the live engine, also verify `dotnet` is on the remote SSH session's `PATH` and `/opt/rr-dotnet/dist/RrDotNet.Dap/RrDotNet.Dap.dll` exists. If OpenSSH is installed elsewhere, adjust both `Adapter` entries in `Replay.pkgdef` **before packaging**. The SSH alias, remote executable and their arguments are fixed by registration, not taken from trace JSON. Only use a trusted host, adapter and launch file.

## Package, install and launch

From this directory, on a machine with Python 3.8+:

```sh
python test_package.py
python build_vsix.py
```

Copy `dist/rr-dotnet.vsix` to Windows. Close Visual Studio and open the VSIX with VSIXInstaller; select the VS 2022 instance, then restart it. The package contains only the manifest and `.pkgdef` registration, is unsigned, and may be blocked by local extension policy. Remove it in **Extensions → Manage Extensions → Installed**. No SDK or compiler is needed to package it.

For indexed mode copy `launch.indexed.json` to Windows and set `history` to the **absolute Linux path to the SQLite file**, not its parent directory. For live replay use `launch.live.json` instead, substituting an **absolute remote Linux trace directory** and a valid rr event (string). It's one launch object, not a VS Code `configurations` array. In **View → Other Windows → Command Window** enable logging, then run **only the launch line for the desired mode** (adjust the Windows path):

```text
DebugAdapterHost.Logging /On /OutputWindow
DebugAdapterHost.Launch /LaunchJson:"C:\replay\launch.indexed.json" /EngineGuid:"{03F3D4F5-A6C7-4697-90F1-C71170DB3CE7}"
DebugAdapterHost.Launch /LaunchJson:"C:\replay\launch.live.json" /EngineGuid:"{E4E11AC1-4195-48A9-92BB-86074D823E43}"
```

The engine GUID selects the registration, not the JSON `type`. This integration does not add an F5 project profile, menu, recording command or Attach to Process support.

## Manual acceptance check (Windows + Linux required)

1. In **Output → Debug Adapter Host Log**, verify an `initialize` response, `launch` with the chosen history file or trace/event, and an entry stop. Failure before `initialize` suggests missing registration/SSH, authentication, remote runtime startup, or non-DAP stdout. If launch fails after initialization, check the remote trace path, DAC and rr replay permissions/CPU compatibility.
2. Inspect **Debug → Windows → Threads**, **Call Stack** and **Locals**; select a managed thread/frame and expand its scopes. Step once and check for a fresh stop. VS controls depend on host version and adapter capabilities: don't assume a Reverse Continue toolbar action, verified source breakpoints or source locals.
3. Stop debugging and check that SSH and the remote replay processes exit. After a broken connection check the Linux host for orphaned rr/GDB processes. Disable verbose logging with `DebugAdapterHost.Logging /Off`; logs can contain paths and values.

**Validation scope:** the automated tests inspect the actual ZIP parts, manifest asset, both engine registrations and their documented GUID/sample pairs. From this directory on Linux, `python3 test_indexed.py` also builds a one-hit temporary SQLite history, starts the actual absolute `cli/rr-dotnet dap` command and checks the indexed launch, entry stop, recorded thread and source frame over stdio. The tests do not exercise VSIXInstaller or a Windows VS debug session. No Windows end-to-end result is claimed. Remote Linux source paths are not mapped to Windows paths; open-file navigation is not guaranteed. The adapter's process IDs refer to Linux, not Windows.

## API references

- Microsoft's [sample engine registration](https://github.com/microsoft/VSDebugAdapterHost/blob/main/src/sample/SampleDebugAdapter.VSIX/AdapterRegistration.pkgdef) and [manifest asset](https://github.com/microsoft/VSDebugAdapterHost/blob/main/src/sample/SampleDebugAdapter.VSIX/source.extension.vsixmanifest): `AD7Metrics\Engine`, the host CLSID and `Microsoft.VisualStudio.VsPackage`.
- [Host executable/arguments](https://github.com/microsoft/VSDebugAdapterHost/wiki/Special-Properties-Recognized-by-the-Debug-Adapter-Host), [command-window walkthrough](https://github.com/microsoft/VSDebugAdapterHost/wiki/Quickly-Testing-a-Debug-Adapter-in-Visual-Studio) and Microsoft's [engine launcher source](https://github.com/microsoft/VSDebugAdapterHost/blob/main/src/tools/EngineLauncher/LaunchEngineCommand.cs) (`/LaunchJson` and `/EngineGuid`).
