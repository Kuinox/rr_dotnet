# Debug a recording in JetBrains Rider

This frontend registers separate **rr .NET: Indexed History** and **rr .NET: Live rr Replay** servers with [LSP4IJ's debugAdapterServer extension point](https://github.com/redhat-developer/lsp4ij/blob/0.30.1/docs/dap/DeveloperGuide.md). LSP4IJ connects Rider's native Debug tool window to the selected adapter over stdin/stdout. There is no separate TCP server, custom protocol parser, or change to Rider's built-in live .NET debugger. This opens existing recordings; it does not record your project.

## Build and install

Target: Rider **2025.2.x**, LSP4IJ **0.30.1**. Use a JDK 21 and Gradle 8.14.3 with network access to the Gradle Plugin Portal, JetBrains downloads/Marketplace and Maven Central. The first build downloads the Rider SDK (several GB extracted).

```sh
cd integrations/rider
gradle test buildPlugin
```

Alternatively, with JDK 21 on PATH and an unpacked Rider 2025.2.4 and LSP4IJ 0.30.1, `python3 package_local.py --rider /path/to/Rider --lsp4ij /path/to/lsp4ij` builds the same plugin layout without Gradle or network access. Add `--test-cp '/path/to/junit-4.13.2.jar:/path/to/hamcrest-core-1.3.jar'` to run the JUnit tests as part of packaging. This local SDK route was used to compile, run the tests and produce the ZIP; an interactive Rider session has not been tested.

Install [LSP4IJ](https://plugins.jetbrains.com/plugin/23257-lsp4ij) in Rider. From **Settings → Plugins → ⚙ → Install Plugin from Disk**, select `build/distributions/rr-dotnet-rider-0.1.0.zip` and restart. No adapter, rr, GDB, .NET runtime or recorded data is bundled in the plugin. Build the repository tools and record or obtain a bundle first (see [project README](../../README.md)).

## Launch

1. Set up the backend in **Rider's own environment** before starting a fresh Rider process. Toolbox may not inherit your terminal PATH.
   - **Indexed History:** put `rr-dotnet` on PATH or set `RR_DOTNET_CLI=/absolute/path/to/checkout/cli/rr-dotnet`. The command is `rr-dotnet dap`; it receives **only indexed histories**.
   - **Live rr Replay:** put `dotnet`, rr and GDB on PATH and set `RR_DOTNET_ADAPTER_DLL=/absolute/path/to/checkout/dist/RrDotNet.Dap/RrDotNet.Dap.dll` after publishing. The command is `dotnet /absolute/path/to/checkout/dist/RrDotNet.Dap/RrDotNet.Dap.dll` with no `dap` argument. Native replay requires Linux, compatible rr/kernel/CPU permissions, and matching runtime artifacts locally.
2. Open **Run → Edit Configurations → + → Debug Adapter Protocol**; choose **rr .NET: Indexed History** or **rr .NET: Live rr Replay** (not a user-defined adapter). Recreate old configurations referencing the former combined server. On **Configuration**, choose **Launch**. No source file, custom server command, listening port or attach address is needed.
3. Edit the launch JSON: use `{"type":"rr-dotnet","request":"launch","history":"/absolute/path/to/bundle/history.sqlite"}` for indexed source hits, **or** `{"type":"rr-dotnet","request":"launch","trace":"/absolute/path/to/bundle/rr","event":5000}` for a raw trace. Pick a recorded event at which managed threads exist. Do not combine `trace` and `history`. Absolute local paths avoid working-directory and remote path mapping issues.
4. Click **Debug**, not Run. At a stop select a thread and frame and expand Variables. Use Rider's normal step and resume controls. While stopped in this adapter, **Run → rr .NET: Step Back** and **rr .NET: Reverse Continue** send DAP `stepBack` and `reverseContinue`; both are also available in Find Action. Reverse continue seeks a backend-defined previous stop, not necessarily the preceding line. Stop the session before switching recordings.

## Browse and seek the indexed timeline

While **Indexed History** is stopped, choose **Run → rr .NET: Indexed Timeline** (also in Find Action). The range selector shows hit counts across up to 32 buckets on the global hit-ID axis. **Browse range** starts a page at the first matching hit in that bucket; it does not move the debugger or constrain later pages to that range. Optionally enter an exact variable name and click **Apply** to filter both counts and pages server-side. **Next** uses the last displayed hit ID as its cursor, even if the server returns fewer than 50 hits; **Previous** restores the prior page. Select a row to inspect recorded values, then **Seek to hit** to move the active debug session. Hit IDs are not rr event numbers. If the session changes or resumes, the old dialog cannot seek; reopen it at the new stop.

The action uses LSP4IJ's [custom DAP client hook](https://github.com/redhat-developer/lsp4ij/blob/0.30.1/docs/dap/DeveloperGuide.md#customize-the-dap-client) to send `rr/overview`, `rr/timeline` and `rr/seek` over the active debug transport, not a second CLI or database connection. It isn't available in live replay or Rider's built-in debugger.

## Verify the integration

`gradle test` checks the launch presets and the typed reverse requests against the LSP4IJ/LSP4J dependencies. For a manual smoke test, open the same sources used for a multi-hit recording, launch an indexed history, step forward across a changed recorded value, then Step Back and compare the selected line/value. Try a C# line breakpoint and reverse continue from a later hit. Stop the session and verify the actions are no longer offered in a normal .NET debug session. Repeat separately with a compatible Linux rr trace; a passing history test does not exercise rr.

The two modes have different semantics: indexed values are observations at recorded source hits, not a live heap; raw replay depends on CLRMD and available symbols and may step by machine instruction. Source navigation requires accessible matching source paths. The indexed timeline dialog browses source hits; the CLI's `query`/`report` can also browse them outside Rider. Headless tests do **not** validate installation, Rider's UI lifecycle, source breakpoint binding or native rr replay. LSP4IJ's [descriptor API](https://github.com/redhat-developer/lsp4ij/blob/0.30.1/src/main/java/com/redhat/devtools/lsp4ij/dap/descriptors/DebugAdapterDescriptorFactory.java) is experimental: other versions of Rider or LSP4IJ are not certified.
