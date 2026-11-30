# Passenger indexed GUI acceptance (Linux)

Passenger pin: **97bfff04bca39037045937bc6451172f0b2edfcb**. Environment: OVH unprivileged Linux container, SDK 11.0.100. GUI verification used a private Xvfb display (TCP disabled) and disposable HOME and XDG directories.

**Current build:** Applied the regenerated `rr-replay.patch` to a fresh checkout at the pin. With a warm NuGet cache, the full `Passenger.slnx`, including `Passenger.Tests`, built with **0 warnings and 0 errors**. No diagnostic suppressions or analyzer overrides were used. The resulting build, including the timeline dialog, was used for the GUI verification below. This was a build, not a run of Passenger's full test suite.

**Timeline GUI:** Used a fresh profile and a 160-hit indexed fixture with two source files. From the running GUI, set a verified breakpoint on `Worker.cs:4` and opened **Run → rr Timeline**. Next page showed hits **101–160**. Applying the exact recorded path to `Worker.cs`, line `4`, and variable `beta` together returned **40 hits**; breakpoint density also counted **40**, with nonzero buckets. Selected hit **#16** and clicked **Seek to selected hit**. The editor and Debug pane showed `Worker.cs:4`, `alpha = 8`, and `beta = 9`. A stdio tap on the real CLI verified paging (`after: 100`), the filters, verified breakpoint and `rr/overview` counts, `rr/seek` response, stopped event and subsequent frame refresh on the **same** connection. No live replay or Windows GUI was tested.

![Passenger's filtered timeline and breakpoint density](timeline-filtered.png)

**Earlier GUI stepping check (before style corrections):** The GUI run used rr_dotnet revision `0d9ba6b3c0a77cd8ea68fe39ac940885f56ab8d3`'s patch, built with only `IDE0008` and `IDE0011` suppressed. It was not repeated after the style-only rebuild. Opened Passenger on a disposable copy of `RrSample` with a ten-hit indexed history referencing that copy of `Program.cs`. Used the actual Run menu → **Open rr Replay**, then **F11** and Run → **Step Back** in the running Avalonia window. The Debug pane showed recorded thread 1. The editor and selected frame moved `Program.cs:3 → :5 → :3`. A transparent stdio tap on the real indexed CLI additionally verified successful `launch`, `stepIn`, and `stepBack` responses, three stopped events and the same three `stackTrace` lines. The two inspected hits had empty captured values. No live rr trace or Windows acceptance is implied.

## Reproduce

Set `RR_ROOT` to the rr_dotnet repository, `HISTORY` to an existing indexed history and `SOURCE` to its matching source folder; use absolute paths. `dotnet` must select SDK 11.0.100 in the Passenger checkout. On a private graphical display (or an isolated Xvfb display with Xauthority), run:

```sh
passenger_rev=97bfff04bca39037045937bc6451172f0b2edfcb
work=$(mktemp -d)
git -C "$RR_ROOT" archive HEAD cli | tar -x -C "$work"
cp "$RR_ROOT/integrations/passenger/rr-replay.patch" "$work/replay.patch"
git init -q "$work/passenger"
cd "$work/passenger"
git fetch -q --depth=1 https://github.com/Zaneris/passenger "$passenger_rev"
git checkout -q --detach FETCH_HEAD
git apply --check "$work/replay.patch" && git apply "$work/replay.patch"
mkdir -p "$work"/home "$work"/pkg
export HOME="$work/home" NUGET_PACKAGES="$work/pkg/"
# Include the trailing slash: AvaloniaHooks.props concatenates NuGetPackageRoot + avalonia/…
dotnet build Passenger.slnx -m:5 -nr:false -p:NuGetPackageRoot="$NUGET_PACKAGES"

export HOME="$work/profile" XDG_CONFIG_HOME="$work/profile/config" XDG_DATA_HOME="$work/profile/data" XDG_CACHE_HOME="$work/profile/cache" XDG_RUNTIME_DIR="$work/profile/runtime"
mkdir -p "$XDG_CONFIG_HOME" "$XDG_DATA_HOME" "$XDG_CACHE_HOME" "$XDG_RUNTIME_DIR" && chmod 700 "$XDG_RUNTIME_DIR"
env -u RR_PASSENGER_TRACE RR_PASSENGER_ADAPTER="$work/cli/rr-dotnet" RR_PASSENGER_HISTORY="$HISTORY" \
  dotnet artifacts/bin/Passenger.App/debug/Passenger.dll "$SOURCE"
```

Open a history with at least two adjacent hits on different lines. In the hamburger menu choose Run → Open rr Replay. Note the selected frame and editor arrow, step into the next hit, then use Step Back and verify both return. This indexed workflow does not need to run project code: the test selected **Open Without Trusting** when opening the source folder. For the timeline check, use a fixture with over 100 hits and at least one recurring line with a captured variable. Set a breakpoint there, open **Run → rr Timeline**, page forward, then apply that recorded file, line and variable together. Check the bucket counts and select a matching hit to seek to. Verify the editor, frame and values after the dialog closes. If verifying a raw stdio capture, run `python3 integrations/passenger/check-timeline-transcript.py /path/to/client.dap /path/to/adapter.dap` in rr_dotnet (one session, no source remapping). It checks the above DAP operations against their actual responses; it does not drive or replace the GUI test. Close the test IDE before deleting the disposable directory.
