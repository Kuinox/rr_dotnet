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

### Optional demo start

Set `RR_PASSENGER_AUTOSTART=1` alongside the existing **indexed** history and adapter environment variables. Passenger attempts replay once after the chosen folder opens and its trust choice is resolved. Choose **Open Without Trusting** to inspect the recording without running project code. This does not auto-trust a project, start ordinary debugging, or start a live trace. Leave the variable unset for the normal manual Run command.

To start at a matching observation, set `RR_PASSENGER_FILE` to the **exact file key in the prepared index** and `RR_PASSENGER_LINE` to a positive source line. Optionally add `RR_PASSENGER_VARIABLE` to require and plot that captured variable. The pane selects and seeks to the first match; if there are no matches it does not seek. For the full 4,334-hit RrSample demo, using its remapped local source path:

```sh
export RR_PASSENGER_AUTOSTART=1 RR_PASSENGER_FILE="$SOURCE/Program.cs"
export RR_PASSENGER_LINE=44 RR_PASSENGER_VARIABLE=adjusted
# Set RR_PASSENGER_HISTORY and RR_PASSENGER_ADAPTER and start Passenger as above.
```

This selects `ComputeScore`'s return statement. The graph keeps the recording-wide hit-ID axis; the table shows only the four return occurrences with `input`, `adjusted`, `fibonacci` and `checksum` side by side. These are selection hints, not breakpoints; set a source breakpoint if you also want breakpoint markers.

## Browse the indexed timeline

**rr Timeline** opens automatically at the first indexed stop, docked next to **Debug** with the editor still visible. It is a Passenger tool window: drag its header to another dock zone, resize the splitter, or hide it and reopen it via **View → Tool Windows → rr Timeline** or **Run → rr Timeline**. The pane stays open when seeking and stepping. It uses the current replay's DAP connection; it never opens SQLite or launches a second adapter.

1. Set a source breakpoint, then click **This line** at an interesting stop to isolate occurrences of its recorded file and line. **Filters…** also accepts an exact captured variable name. **All hits** clears the filters.
2. Read the recording left to right in hit-ID order, **not elapsed time**. The upper bars count matches. A breakpoint dot represents the **first actual matching breakpoint hit** in its bucket, not the midpoint; hover or click it to inspect or seek. The cursor tracks the active debugger stop.
3. Below the density chart is the selected variable's numeric trend. Click a variable's **column header** to change it. With the bundled adapter the plot spans the recording: each nonempty bucket provides its first and last numeric samples plus a min/max range. A point click seeks a real sample, not a synthetic interpolation. With an older adapter, or when trending a different name from the active variable filter, the plot is labeled **Page** and spans the loaded occurrences instead. Nonnumeric/unavailable values remain visible in the table, not as invented zeroes in the chart.
4. The table has one row per hit and a named column for each local/argument captured on the page. A dash means not captured; changed values are emphasized relative to the preceding occurrence on the page. Click a row to seek while keeping the pane open. The editor, debug values, table and cursor reflect subsequent steps. **‹ / ›** page up to 100 occurrences at a time without seeking. For a larger view, drag the upper edge of the bottom dock upward.

![Docked timeline with the editor, breakpoint markers, variable trend and values table](timeline-docked.png)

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
* Open matching source at its recorded path for source navigation. Ordinary source breakpoints are forwarded; binding, available values and step granularity depend on the selected adapter. Indexed steps move between captured hits, not arbitrary machine instructions. No Passenger-specific Hot Reload, expression execution, exception/function/data breakpoint handling, or recording UI is added.
* Headless smoke test (Python 3, .NET 10 SDK, Git): from rr_dotnet run `python3 integrations/passenger/smoke.py /path/to/passenger`. This checks the patch applies to a clean copy of the pin, compiles the patch's actual launcher, tests ambiguous inputs and trace arguments, and exercises the indexed launcher against the real CLI over stdio (initialize, launch, configurationDone, threads, forward/reverse, disconnect).
* The full pinned solution built on Linux with SDK 11.0.100: zero warnings and errors, no diagnostic suppressions. The real GUI exercised native docking, indexed timeline paging, filtering, breakpoint mark seek, variable trends and step synchronization. An earlier launcher check also verified Step Into and Step Back. See [GUI acceptance, screenshot and reproduction](GUI-ACCEPTANCE.md). Live rr replay, reverse-continue to a breakpoint, and a regular F5 launch were not verified in that GUI check.
