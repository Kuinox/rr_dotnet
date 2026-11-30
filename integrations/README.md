# Open a recording in an IDE

- [JetBrains Rider](rider/README.md)
- [Visual Studio](visual-studio/README.md) (not Visual Studio Code)
- [Passenger](passenger/README.md) — source patch for the public **Zaneris/passenger** C# IDE. An authenticated lookup for `Kuinox/Passenger` returned 404; compatibility with a separate fork is unknown.

Each client uses DAP over stdin/stdout. **Choose both the appropriate adapter executable and the matching launch request**; `history` and `trace` are not interchangeable. These integrations open existing recordings rather than launching a new recording of your project.

| To inspect… | Start this adapter | Fields in the DAP `launch` request |
|---|---|---|
| Recorded source hits and values (SQLite index) | `/abs/checkout/cli/rr-dotnet dap` | `{"history":"/abs/bundle/history.sqlite"}` |
| Native rr replay, inspected via GDB/CLRMD | `dotnet /abs/checkout/dist/RrDotNet.Dap/RrDotNet.Dap.dll` | `{"trace":"/abs/bundle/rr","event":"5000"}` (choose an event in your trace) |

## Prepare and check the adapter

For indexed replay, keep `cli/rr-dotnet` with its Python modules and use the supported Python version listed in the [root guide](../README.md). Opening an existing index does **not** require rr, GDB or replay-capable hardware. Matching source files are needed for source navigation. For live replay, build the tools per the root guide, then verify that `rr replay /abs/bundle/rr` works on the **Linux machine running the adapter**. It needs rr, GDB, matching runtime/DAC files, and working kernel/CPU permissions. Quit the manual replay before launching from the IDE.

If an IDE fails before loading a recording, test its exact adapter command from the client machine:

```sh
python3 integrations/check-adapter.py -- /abs/checkout/cli/rr-dotnet dap
python3 integrations/check-adapter.py -- dotnet /abs/checkout/dist/RrDotNet.Dap/RrDotNet.Dap.dll
# With a trusted executable wrapper on an SSH host, for example:
python3 integrations/check-adapter.py -- ssh -o BatchMode=yes -T replay-host /opt/rr-dotnet/start-adapter
```

The check sends `initialize`, prints the advertised reverse-step capability, then closes stdin. It does not load a trace or test the IDE UI. Use absolute paths in the **adapter host's** filesystem. Do not start the program being debugged as the adapter, use `dotnet run` (build banners can corrupt stdout), or allocate a terminal. With SSH, keep login banners off stdout, verify host keys, and use your normal key/agent; don't put secrets in project files. See each IDE guide for packaging, launch options, tests and limitations.
