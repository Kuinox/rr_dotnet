# Docked timeline acceptance (Linux x64)

**Build:** Passenger `97bfff04bca39037045937bc6451172f0b2edfcb` plus `rr-replay.patch`, .NET SDK 11.0.100, unprivileged OVH container. The full `Passenger.slnx` built with **0 warnings and 0 errors**, without analyzer overrides. The self-contained `linux-x64` Release publish was used for the desktop test. The complete upstream unit suite was not run.

## Real GUI results

Tested the actual Avalonia window using X11 input on a private Xvfb display, with a disposable profile and a deterministic 192-hit indexed fixture (`Program.cs`). A stdio tap recorded the existing debug connection to the real indexed CLI. This was an indexed GUI test, not a live rr trace or a Windows run.

| Action | Observed result |
|---|---|
| Run → Open rr Replay | The **rr Timeline** dock appeared at the first stop without a second command or dialog. The editor and Debug pane remained visible. Dragging the dock splitter increased its height. |
| Next page, choose the `beta` column | Rows **101–192** appeared, with `beta`, `sample` and `tick` as separate columns. The variable series covered the entire recording, not just page 2; its range **17.953–26.045** agreed with SQLite. |
| This line, then filter on `beta` | Filters identified `Program.cs:6` and returned **96** occurrences. Verified breakpoint markers were present at actual recorded hits. |
| Hover and click breakpoint marker **#105** | Sent `rr/seek` on the same connection. The source arrow moved to line 6 and the debug values and selected table row showed `beta = 19.228`, `tick = 52`. The dock did not close. |
| F10 | At **#106**, `Program.cs:7`, the source and debugger showed `beta = 18.675`. The timeline's current cursor advanced; the line-6 occurrence filter remained in place, rather than fabricating a row for line 7. |
| Drag timeline header to **Right Top** | Passenger displayed the drop preview and docked the same pane beside the editor. No custom floating window was used. |

![Published Passenger desktop, after clicking the breakpoint marker](timeline-docked.png)

The release archive is `artifacts/passenger-visual/Passenger-linux-x64.tar.gz` (checksum in the adjacent `SHA256SUMS`). Extract it, then use an absolute history path and the matching sources:

```sh
tar -xzf artifacts/passenger-visual/Passenger-linux-x64.tar.gz
env -u RR_PASSENGER_TRACE RR_PASSENGER_ADAPTER="$PWD/passenger/cli/rr-dotnet" \
    RR_PASSENGER_HISTORY=/absolute/history.sqlite \
    ./passenger/passenger /absolute/recorded-source
```

Indexed replay needs Linux x86-64/glibc, X11 or XWayland, X11/ICE/SM and fontconfig/FreeType with a system font, and Python 3.9+ with SQLite. The archive includes the .NET runtime and the indexed CLI with `rr/series`. No SDK, system `dotnet`, or rr binary is needed to explore an existing history.

## Full demo autostart

On a separate fresh profile we used the full 4,334-hit `RrSample` index, remapped to a disposable source copy. With the opt-in environment from the [README](README.md), selecting **Open Without Trusting** started indexed replay automatically; no Run or Open Replay action was clicked. The timeline opened at #83, with the recording axis **#1–#4334** and exactly four `ComputeScore` returns on `Program.cs:44`: **83, 242, 647, 4180**. All four columns (`adjusted`, `checksum`, `fibonacci`, `input`) were visible alongside the source. The history checksum did not change.

![Autostart demo with four returns on the full recording axis](timeline-demo.png)

## Repeat the checks

1. Apply the patch to a clean checkout as in the [installation instructions](README.md). To use a nondefault NuGet cache on Linux, include the trailing slash in `NUGET_PACKAGES` and pass `-p:NuGetPackageRoot="$NUGET_PACKAGES"`. Build with `dotnet build Passenger.slnx`; for the executable use `dotnet publish src/Passenger.App/Passenger.App.csproj -c Release -r linux-x64 --self-contained true`.
2. Use a history with over 100 hits, recurring source lines, and at least one changing numeric variable. On a private graphical display, set `HOME` and the XDG directories to a disposable profile. Launch as above. Open rr replay, verify auto-show, page forward, set a source breakpoint, apply a line and variable filter, choose a numeric column, click an actual breakpoint marker, and step. Verify the frame, values, cursor, and persistent filter. Drag the title to another docking zone and verify that the same timeline moves.
3. If logging raw stdio packets, run `python3 integrations/passenger/check-timeline-transcript.py /path/to/client.dap /path/to/adapter.dap` (one session, no source path remapping). This checks paging, filters, a nonempty numeric series, breakpoint density, a seek to a real breakpoint hit, subsequent stop/source refresh and step synchronization. It checks wire responses; it does not replace the visual docking test.
