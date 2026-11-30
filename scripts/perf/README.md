# Managed history recorder benchmark

```sh
# Linux, Python 3, git, .NET 10 SDK, writable /dev/shm.
python3 scripts/perf/bench-recorder.py --baseline 0d9ba6b3 --pairs 8 --iterations 7000
```

The harness builds and instruments one C# workload. Both variants run identical woven IL; only `History.cs` in the recorder DLL differs. Each process warms up 256 calls, then measures 49,000 hits in a single thread with a stopwatch and `GC.GetAllocatedBytesForCurrentThread()`. Each pair alternates run order. After timing, the harness verifies sequence-point counts and the ordered JSON records, ignoring the process-specific OS thread ID. Use `--history-dir` to change the default tmpfs destination.

| OVH, .NET SDK 10.0.108, eight pairs | Before | After |
| --- | ---: | ---: |
| Median recording loop | 399.37 ms | 362.40 ms |
| Median managed bytes per hit | 5,313.52 | 344.00 |

Allocation fell 93.5% in this workload. The candidate was faster in six of eight pairs; the 9.3% wall-time improvement is noisier (ranges **361–1,300 ms** before and **284–726 ms** after). These measurements used `taskset -c 4`, `/dev/shm`, tiering disabled, and no caller stacks. They exclude app startup and do not predict disk, rr, or contended multi-thread performance. Baseline `History.cs` blob: `c2295087`; measured candidate: `e66862cc`.

The recorder caches at most one JSON writer/buffer pair with backing capacity ≤16 KiB. Larger records are written in full and their buffers are not kept for the next hit. Common numeric and character locals format into stack scratch space without changing JSON value types. There is still one `write` per complete newline-terminated record, and the injected per-hit argument arrays and boxing still allocate.
