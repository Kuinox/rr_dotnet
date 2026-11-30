# Accepting a Linux replay host

Run as the ordinary account that will use the debugger. Do not weaken a shared machine's ptrace, perf or container policy to run a test. The hardware gate is separate from the managed-only test suite.

```sh
cli/rr-dotnet doctor --probe-rr   # versions, kernel hints, temporary rr record -n + rr replay -a
scripts/test.sh                 # instrumenter, index, protocol and fixtures
scripts/smoke.sh                # real managed recording, index correlation and live CLRMD walk
```

`doctor` without `--probe-rr` is informational. `--probe-rr` returns nonzero if actual recording or replay fails; merely finding the rr binary, or observing a favorable `perf_event_paranoid`, is not success. The optional probe does not download software, change sysctls, or keep its trace. A successful probe does not validate .NET.

For a manual reverse source-breakpoint check on that host, use a fresh directory. The event must be from *this* recording, at a point where the function has already been JIT-compiled:

```sh
scripts/build.sh
dotnet build samples/RrSample -c Debug
bundle=$(mktemp -d)/recording
app=samples/RrSample/bin/Debug/net10.0/RrSample.dll
src="$PWD/samples/RrSample/Program.cs"
cli/rr-dotnet record --method ComputeScore --out "$bundle" "$app" acceptance
event=$(cli/rr-dotnet query "$bundle/history.sqlite" --file "$src" --line 44 --variable input | \
  python3 -c 'import sys,json; xs=list(map(json.loads,sys.stdin)); assert len(xs)==4; print(xs[-1]["event"])')
dotnet run --project tools/RrClrmdProbe -- --verify-breakpoint \
  "$bundle/rr" "$event" "$bundle/app/RrSample.dll" "$src" 44 reverse
```

The probe must report a **hit** on the installed breakpoint; a verified binding or an `initialize` response alone is insufficient. Keep the exact CLI output, rr/GDB/runtime versions, CPU model and exit status with the results. Never attach a real customer trace: both indexed values and the raw recording may include secrets.
