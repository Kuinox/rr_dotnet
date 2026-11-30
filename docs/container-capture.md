# Capture with one writable volume

`rr-dotnet record --single-writable-dir --out /captures/run-01 /app/App.dll` creates a **new** private bundle below an existing writable mount. `/app` and the installation may be read-only. Supply a fresh bundle name for every attempt, including after failed runs. The command stages the app, instruments the staged copy, runs it and builds the SQLite index. No SDK build, NuGet restore, or package install should happen at capture time.

## Read-only Docker example (managed-only)

Outside the capture container, run `./scripts/build.sh` with the repo SDK (or unpack prepublished tools with the same layout). Prepare a tools directory with `cli/rr-dotnet`, `cli/rrhistory/`, and `dist/RrDotNet.Instrument/` from the same revision. Build the target separately; `/app` needs the complete framework-dependent output, including its `.runtimeconfig.json`, `.deps.json`, and matching sidecar portable PDBs. Use a runtime image with Python 3.9+ (including `sqlite3`) and the .NET 10 runtime on `PATH`. For example, prepare this image once:

```dockerfile
FROM mcr.microsoft.com/dotnet/runtime:10.0
RUN apt-get update && apt-get install -y --no-install-recommends python3 && rm -rf /var/lib/apt/lists/*
```

```sh
# TOOLS and APP_OUT are absolute host paths to the two prepared directories.
mkdir -p ./captures
# Use --workdir deliberately: the application's current directory is NOT changed by the CLI.
docker run --rm --read-only --network none --ipc=none \
  --user "$(id -u):$(id -g)" --cap-drop ALL --security-opt no-new-privileges \
  --mount "type=bind,source=$TOOLS,target=/tools,readonly" \
  --mount "type=bind,source=$APP_OUT,target=/app,readonly" \
  --mount "type=bind,source=$PWD/captures,target=/captures" \
  --workdir /app rr-dotnet-runtime \
  python3 -B /tools/cli/rr-dotnet record --managed-only --single-writable-dir \
  --out /captures/run-01 /app/App.dll arg1
```

Here `--managed-only` provides indexed source history but **not native replay**. No writable `/tmp` mount is supplied. `--ipc=none` avoids Docker's usual separate `/dev/shm` tmpfs; only use it with workloads that don't need POSIX shared memory. `/proc`, device nodes, pipes and Docker's own special mounts aren't persistent capture volumes. Depending on Docker's user mapping, the output may need different host ownership. The bundle should be on a writable local Linux filesystem suitable for SQLite and executable .NET mappings.

## Where writes go

* Staged outputs go into `app/`; the write permission needed to replace DLLs/PDBs is added on the **copied directory**, not the source. `hits.jsonl`, `history.sqlite` and (native mode) `rr/` remain at the usual bundle locations. Index assembly uses a temporary database next to the destination and atomic rename. SQLite spill files use the bundle's `SQLITE_TMPDIR`.
* `.capture/` contains private `tmp`, HOME, XDG config/cache/data/state/runtime directories, .NET CLI home, bundle extraction and NuGet locations, and rr metadata. The weaver, recorded app, `rr record`, and `rr dump` inherit these settings. Python does not write bytecode into the CLI installation. No `chdir`: a program that writes `./output.txt` from `/app` still fails. Configure that program explicitly to write under `/captures`, or deliberately choose a writable working directory. Scratch and traces may contain sensitive data. Keep the bundle together for replay; delete it as a unit when finished.
* This flag **redirects conventional paths; it is not confinement**. Use OS permissions or mounts to enforce the boundary. Applications, profilers, inherited diagnostic/logging options, native libraries, SDK tools invoked by the application, and custom absolute paths may still request other locations. Use a clean environment. A read-only image does not by itself disable writes to pre-opened file descriptors or every virtual filesystem. Use a short absolute bundle path (Linux Unix-socket names have length limits).

## Native rr

Use a trusted Linux x86-64 image with a supported rr 5.9+ installed, both `rr` and `dotnet` on `PATH`, and omit `--managed-only`. Use the **same** mounts; don't assume that adding a `/tmp` tmpfs fixes unsupported rr builds. Unlike the managed-only example this requires a working hardware PMU, ptrace, and permission for `perf_event_open`. Run on an rr-capable host with an admin-approved seccomp/capability policy allowing those operations; the managed-only `--cap-drop ALL` example isn't a native rr security profile. Avoid blanket `--privileged` for untrusted code. Replay also needs matching binaries/symbols and a compatible rr environment.

`-o <bundle>/rr` selects the trace, but alone is insufficient: upstream rr 5.9.0 `Session::create_shared_mmap` creates and unlinks `rr-shared-*` files in `tmp_dir()`. That function prefers `RR_TMPDIR`, then `TMPDIR`, then `/tmp`. We set both. rr can also open a CPU lock independently of `-o`: `_RR_TRACE_DIR` and `_RR_CPU_LOCK_FILE` are both pointed into `.capture/rr`. See [util.cc](https://github.com/rr-debugger/rr/blob/5.9.0/src/util.cc), [Session.cc](https://github.com/rr-debugger/rr/blob/5.9.0/src/Session.cc), and [TraceStream.cc](https://github.com/rr-debugger/rr/blob/5.9.0/src/TraceStream.cc). Optional rr debugging helpers and older/vendor builds can have other assumptions; no alternate helper path is silently mounted. Probe **your actual rr binary** under the same mounts, cwd, user and security policy, not just `rr --version`:

```sh
# In the capture image (or an equivalent shell invocation). /captures/probe must be new.
p=/captures/probe; mkdir -m 700 "$p" || exit 1
mkdir "$p/tmp" "$p/home" "$p/meta"
export HOME="$p/home" TMPDIR="$p/tmp" RR_TMPDIR="$p/tmp" _RR_TRACE_DIR="$p/meta" _RR_CPU_LOCK_FILE="$p/meta/cpu_lock"
rr record -n -o "$p/rr" /bin/true && rr dump "$p/rr" >/dev/null
```

The `record` step must exit successfully, as must `dump`. If an rr build insists on a fixed scratch path, either use a compatible rr or mount a subdirectory **of the same writable volume** at that path; that is a second mountpoint, not a guarantee of the flag. Some apps require an actual shared-memory filesystem and cannot use the strict recipe.

## Verification

`python3 -B -m unittest discover -s tests/single-writable-dir -v` builds a test app before confinement, then captures it using the prepublished weaver with unprivileged Linux Landlock write restrictions. The test checks read-only inputs, real emitted/indexed hits, unchanged cwd, temp/home redirection, and a negative control outside the output mount. It skips if the kernel lacks usable Landlock or the test prerequisites are unavailable. The OVH managed-only run passed. An actual rr 5.9.0 probe on OVH showed trace metadata and the CPU lock under the chosen paths, then `perf_event_open` returned `EPERM` before the target ran. **That was not a successful native capture**: later rr shared-mapping writes are source-confirmed, not observed on OVH. Separately, the actual rr 5.9.0 binary successfully dumped an explicit, synthetic one-event trace with filesystem writes denied, no writable `/tmp`, and stdout already open. No scratch creation was observed during that dump. Neither a native .NET recording nor the Docker example itself was run to completion there.
