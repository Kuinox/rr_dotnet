# Timeline protocol smoke

From the repo root, with Python 3.9+ and the .NET 10 SDK:

```sh
python3 integrations/visual-studio/ProtocolSmoke/run.py
```

On Windows use `py -3` in place of `python3`. Set `DOTNET` to the `dotnet` executable if it is not on PATH. First run needs NuGet restore. NU1701 warnings are expected: the pinned VS SDK packages supply .NET Framework assemblies. The smoke intentionally loads them at runtime, unlike the VSIX which uses Visual Studio's copies.

The runner indexes a temporary three-hit bundle, then starts one `rr-dotnet dap` process with redirected stdio. No recording, rr installation, VS instance or display is required. `SmokeHost` supplies the IDE context and session events, not the wire protocol. Microsoft's `DebugProtocolHost` implements the operations passed to the linked production `TimelineClient.cs`. The smoke checks a conditional breakpoint overview, invalid and valid seeks, the host's stack after a client seek, the client's cursor after a host step, stop notifications, pane reconnection and ended-session rejection. It does not test VSIX registration discovery or UI loading inside Visual Studio.
