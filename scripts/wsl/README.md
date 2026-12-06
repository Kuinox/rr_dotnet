# Try indexed replay from Windows over WSL2

Use an **existing WSL2 distro** that you own, Windows PowerShell 5.1+ or PowerShell 7, and Python 3.9+ on Windows and inside the distro. The Windows Python is only for the acceptance driver. The demo needs no .NET SDK, rr, GDB, VS Code or admin privileges. For interactive use, install the project's `rr-dotnet` extension in **Windows VS Code** (not the WSL extension host).

1. Put a trusted checkout on a Windows drive visible to WSL, with LF line endings and an executable `cli/rr-dotnet` under WSL. For example, when cloning, `git -c core.autocrlf=false clone ...`. Do not change global Git settings. Both the checkout and demo destination must be reachable inside that distro (`wslpath`).
2. In Windows PowerShell at the repo root, find your exact distro name, then run:

   ```powershell
   wsl.exe --list --verbose
   .\scripts\wsl\Test-RrWsl.ps1 -Distro 'Ubuntu-24.04'
   ```

   The default demo directory is `$env:LOCALAPPDATA\rr-dotnet\wsl-demo`. Override with `-DemoDir 'D:\My Debug Demos\fixture'`. Use an absent directory; an unchanged prior demo is reusable. The helper refuses to overwrite an unrelated directory or modified generated files. Use `-Python 'C:\path\to\python.exe'` if needed. If local policy prohibits running scripts, do not change it: invoke `py -3 .\scripts\wsl\acceptance.py --distro Ubuntu-24.04 --repo "$PWD" --demo-dir "$env:LOCALAPPDATA\rr-dotnet\wsl-demo"` directly.
3. For the visual demo, open the generated workspace in Windows VS Code:

   ```powershell
   code "$env:LOCALAPPDATA\rr-dotnet\wsl-demo\rr-wsl.code-workspace"
   ```

   Open `Fixture.cs`, set a breakpoint on **line 7**, choose **WSL2: indexed source history demo**, and press F5. Continue twice: the same line is reached with `remaining` equal to `2`, then `1`. Reverse continue revisits the first hit. The timeline lists the five illustrative hits; `sourceFileMap` maps the capture's `/recorded/rr-wsl` prefix to the local demo directory. This is a precomputed history matching the source, **not an rr recording or an actual capture of the program**.

The controller reads the raw distro-list bytes, checks that the specified distro reports version 2, then invokes programs through `wsl.exe --exec`, without a remote shell. It verifies the byte-framed DAP session rather than treating a zero process exit as a debugger pass. `-ProbeRr` additionally invokes the installed distro's `rr-dotnet doctor --probe-rr`; the optional native capability check may fail when WSL lacks usable perf counters. This does not invalidate indexed replay. The scripts do not install a distro, convert its version, change policy, configure services or modify perf/security settings. Running them may start the chosen distro. To remove the fixture, delete only the demo directory you chose.
