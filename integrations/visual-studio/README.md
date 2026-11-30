# rr .NET in Visual Studio 2022 (Windows x64)

This VSIX registers three engines in Visual Studio's Debug Adapter Host. Indexed history runs through Python on Windows or on the Linux host. Live replay starts the .NET adapter DLL directly on Linux over SSH. Both remote registrations retain their original engine GUIDs.

| Data | VS engine | Launch file |
|---|---|---|
| History on this Windows PC | rr .NET indexed history (Windows local) | `launch.local.json` |
| History on Linux | rr .NET indexed history (SSH) | `launch.indexed.json` |
| Live rr trace on Linux | rr .NET live replay (SSH) | `launch.live.json` |

## Local history: no SSH or Linux required

Install Python 3.9+ for Windows and place a checkout at `C:\rr-dotnet`. In PowerShell:

```powershell
py -3 -m venv C:\rr-dotnet\.venv
& C:\rr-dotnet\.venv\Scripts\python.exe C:\rr-dotnet\cli\rr-dotnet dap --help
```

Copy the completed `history.sqlite` to Windows and edit `history` in `launch.local.json` to its absolute Windows path (escape backslashes in JSON). The registered adapter is the venv's console `python.exe`; it runs the extensionless CLI as a Python script. No .NET SDK, rr, GDB, or SSH configuration is needed for this mode. Local **trace** replay is not supported; to use a trace, select the SSH engine instead.

## Linux history or live replay over SSH

Place a checkout at `/opt/rr-dotnet`. Remote indexed history needs Python 3.9+ for `/opt/rr-dotnet/cli/rr-dotnet dap`. For live replay, run `scripts/build.sh` there; verify `dotnet`, rr, GDB, a compatible runtime/DAC and `rr replay` work on that host. The live registration runs `dotnet /opt/rr-dotnet/dist/RrDotNet.Dap/RrDotNet.Dap.dll` directly, without the Python CLI.

Install Windows OpenSSH and configure `%USERPROFILE%\.ssh\config`, e.g.:

```sshconfig
Host rr-dotnet-replay
    HostName replay.example.net
    User replay
    IdentityFile ~/.ssh/id_ed25519
```

Connect once, verifying the host key fingerprint independently. Test from PowerShell:

```powershell
& C:\Windows\System32\OpenSSH\ssh.exe -T -o BatchMode=yes -o StrictHostKeyChecking=yes rr-dotnet-replay 'exec /opt/rr-dotnet/cli/rr-dotnet dap --help >/dev/null'
$LASTEXITCODE  # expect 0 and no stdout
```

Do not emit shell startup banners on stdout: SSH carries binary DAP frames there. Set `history` in `launch.indexed.json` to an absolute Linux **file** path or `trace` and `event` in `launch.live.json` to an absolute Linux trace **directory** and a valid rr event string. No traces or histories are transferred by the adapter.

## Package, install and launch

If the default paths do not match your machine, edit `Adapter` (absolute Windows executable) and/or `AdapterArgs` in the appropriate `Replay.pkgdef` section before packaging. Keep the example checkout locations free of spaces to avoid additional command-line quoting. From this directory:

```sh
python test_package.py
python build_vsix.py
```

Copy `dist/rr-dotnet.vsix` to Windows, close Visual Studio, and open it with VSIXInstaller for the VS 2022 instance. Restart VS. The package contains registration only, is unsigned, and may be blocked by local policy. It does not install Python or any backend. To remove it, use **Extensions → Manage Extensions → Installed**.

Copy the desired JSON file to Windows (examples below use `C:\replay`). In **View → Other Windows → Command Window**, enable logging and run **one** matching launch line:

```text
DebugAdapterHost.Logging /On /OutputWindow
DebugAdapterHost.Launch /LaunchJson:"C:\replay\launch.local.json" /EngineGuid:"{2B1E4FFC-3AD2-484E-91DB-5BD29E59076C}"
DebugAdapterHost.Launch /LaunchJson:"C:\replay\launch.indexed.json" /EngineGuid:"{03F3D4F5-A6C7-4697-90F1-C71170DB3CE7}"
DebugAdapterHost.Launch /LaunchJson:"C:\replay\launch.live.json" /EngineGuid:"{E4E11AC1-4195-48A9-92BB-86074D823E43}"
```

The engine GUID selects the transport, not the JSON `type`. The launch file contains one object, not a VS Code `configurations` array. No F5 project profile, recording command or Attach to Process integration is installed.

## Verification and limits

Run `python -m unittest discover -v` here from the checkout. The tests check the packaged manifest, all three engine commands, and the documented GUID/sample pairs. A stdio test indexes a one-hit fixture, launches the unified CLI with the history's absolute path, and checks the recorded thread and source frame. These checks do not exercise Windows VSIXInstaller, the VS UI or a remote rr replay.

For manual acceptance, try each desired transport. Check **Output → Debug Adapter Host Log** for `initialize`, successful `launch` and an entry stop, then inspect **Threads**, **Call Stack**, and **Locals**. If initialization fails, check Python/CLI paths or SSH startup. If launch fails, verify the path on the adapter machine, and for live replay check the DAC and rr compatibility. Stop debugging and check for orphaned remote processes after a broken connection. Disable verbose logging with `DebugAdapterHost.Logging /Off`; logs can contain paths and values. Recorded paths may not resolve on Windows; VS reverse-action UI and source navigation are not guaranteed.

## API references

- Microsoft's [engine registration](https://github.com/microsoft/VSDebugAdapterHost/blob/main/src/sample/SampleDebugAdapter.VSIX/AdapterRegistration.pkgdef) and [manifest asset](https://github.com/microsoft/VSDebugAdapterHost/blob/main/src/sample/SampleDebugAdapter.VSIX/source.extension.vsixmanifest): `AD7Metrics\Engine`, host CLSID and `Microsoft.VisualStudio.VsPackage`.
- [Host executable/arguments](https://github.com/microsoft/VSDebugAdapterHost/wiki/Special-Properties-Recognized-by-the-Debug-Adapter-Host), [command-window walkthrough](https://github.com/microsoft/VSDebugAdapterHost/wiki/Quickly-Testing-a-Debug-Adapter-in-Visual-Studio) and Microsoft's [engine launcher source](https://github.com/microsoft/VSDebugAdapterHost/blob/main/src/tools/EngineLauncher/LaunchEngineCommand.cs) (`/LaunchJson` and `/EngineGuid`).
