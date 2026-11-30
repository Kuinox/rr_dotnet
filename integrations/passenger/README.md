# Replay a .NET recording in Zaneris Passenger

**This is a source patch, not a plugin for the stock IDE.** It targets the public Avalonia C# IDE [Zaneris/passenger at 97bfff04](https://github.com/Zaneris/passenger/tree/97bfff04bca39037045937bc6451172f0b2edfcb). No `Kuinox/Passenger` source was identified; compatibility with a separate Kuinox fork is **not verified**.

At this revision [`DebugSession.AdapterStart` and `LaunchAsync`](https://github.com/Zaneris/passenger/blob/97bfff04bca39037045937bc6451172f0b2edfcb/src/Passenger.App/Debugging/DebugSession.cs) start Passenger's bundled CLR adapter with private flags and program-launch arguments. A VS Code `launch.json` won't replace that adapter. The patch adds a separate local stdio replay session via Passenger's `ProcessEnd` and `DapConnection`; its [`DebugController`](https://github.com/Zaneris/passenger/blob/97bfff04bca39037045937bc6451172f0b2edfcb/src/Passenger.App/Debugging/DebugController.cs) opens the result in a normal Debug tab. Existing F5 launches and attach-to-process keep the built-in debugger.

## Install in a separate checkout

From the **rr_dotnet** root (the shell examples use Linux):

```sh
RR_ROOT="$PWD"
git clone https://github.com/Zaneris/passenger /path/to/passenger
cd /path/to/passenger
git checkout --detach 97bfff04bca39037045937bc6451172f0b2edfcb
git apply --check "$RR_ROOT/integrations/passenger/rr-replay.patch"
git apply "$RR_ROOT/integrations/passenger/rr-replay.patch"
just build
```

Use [Passenger's build prerequisites](https://github.com/Zaneris/passenger/blob/97bfff04bca39037045937bc6451172f0b2edfcb/CONTRIBUTING.md#setting-up), including .NET SDK 11.0.100 and `just`. Do not patch an installed binary. To uninstall from this checkout, `git apply -R "$RR_ROOT/integrations/passenger/rr-replay.patch"` and rebuild.

## Open an indexed history

From the patched Passenger checkout, start a fresh IDE on the **recorded source**:

```sh
env -u RR_PASSENGER_TRACE RR_PASSENGER_ADAPTER="$RR_ROOT/cli/rr-dotnet" \
  RR_PASSENGER_HISTORY='/absolute/path/to/history.sqlite' \
  just run '/absolute/path/to/recorded/solution'
```

Select **Run → Open rr Replay**. Passenger starts `/absolute/path/to/cli/rr-dotnet dap` with redirected stdin/stdout, then sends `launch` with `{"history":"/absolute/path/to/history.sqlite"}`. No shell command is taken from the solution. The history must already have been indexed; the launch does not record or build the program. Inspect threads, frames and captured variables in the Debug tab. Use **Step Into**, **Step Back**, or a source breakpoint with **Resume Program** / **Reverse Continue**. Reverse actions are enabled only for a paused replay whose adapter advertised `supportsStepBack`.

## Optional: live rr trace (Linux)

Run `./scripts/build.sh` from the rr_dotnet checkout with its repo SDK first. Put `dotnet` on Passenger's PATH and point the integration at the **published DLL**:

```sh
env -u RR_PASSENGER_HISTORY \
  RR_PASSENGER_ADAPTER="$RR_ROOT/dist/RrDotNet.Dap/RrDotNet.Dap.dll" \
  RR_PASSENGER_TRACE='/absolute/path/to/rr/trace' RR_PASSENGER_EVENT=5000 \
  just run '/absolute/path/to/recorded/solution'
```

The same menu action runs `dotnet /absolute/path/to/dist/RrDotNet.Dap/RrDotNet.Dap.dll` and sends `launch` with `trace` and `event` (default `"5000"`). Use an event where the managed process exists. This mode requires working local rr replay, GDB, .NET runtime/DAC, matching binaries and symbols. It is not remote/container debugging. A Linux rr trace is not a portable indexed history.

## Limits and verification

* Restart the patched IDE to change inputs. Exactly one input variable must be set. Paths are literal absolute paths; the history CLI must be executable, or for live replay the adapter DLL must be readable. Launch from a trusted shell/environment.
* Open matching source at its recorded path for source navigation. Ordinary source breakpoints are forwarded; binding, available values and step granularity depend on the selected adapter. Indexed steps move between captured hits, not arbitrary machine instructions. No Passenger-specific Hot Reload, expression execution, exception/function/data breakpoint handling, recording UI, or custom history/timeline pane is added.
* Headless smoke test (Python 3, .NET 10 SDK, Git): from rr_dotnet run `python3 integrations/passenger/smoke.py /path/to/passenger`. This checks the patch applies to a clean copy of the pin, compiles the patch's actual launcher, tests ambiguous inputs and trace arguments, and exercises the indexed launcher against the real CLI over stdio (initialize, launch, configurationDone, threads, forward/reverse, disconnect).
* The full pinned solution built on Linux with SDK 11.0.100: zero warnings and errors, no diagnostic suppressions. In a separate real-GUI check of the launcher before the style-only corrections, an indexed replay moved from `Program.cs:3` to `:5` with Step Into and back to `:3` with Step Back. See [GUI acceptance and reproduction](GUI-ACCEPTANCE.md) for the distinction between the two runs. Live rr replay, reverse-continue to a breakpoint, and a regular F5 launch were not verified in that GUI check.
