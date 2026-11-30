# Check the packaged Rider timeline protocol

This headless test uses the `TimelineServer` interface **from the installable plugin JAR** and the DAP transport from LSP4IJ. It launches the actual indexed CLI, requests an overview and a page, checks that browsing did not move the current hit, then seeks and checks both the `goto` stop and updated position. It doesn't launch Rider or test the dialog rendering.

From the repository root, on Linux or macOS with JDK 21 on PATH, set `RIDER` and `LSP4IJ` to the distribution/plugin roots (each containing `lib/`) and `HISTORY` to an existing index with at least two hits:

```sh
(
  set -eu
  tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
  python3 -m zipfile -e integrations/rider/build/distributions/rr-dotnet-rider-0.1.0.zip "$tmp"
  cp="$tmp/rr-dotnet-rider/lib/*:$LSP4IJ/lib/*:$RIDER/lib/*"
  javac --release 21 -cp "$cp" -d "$tmp" integrations/rider/smoke/TimelineWireSmoke.java
  java -cp "$tmp:$cp" rr.rider.TimelineWireSmoke "$PWD/cli/rr-dotnet" "$HISTORY"
)
```

Substitute the relevant ZIP filename when testing a different plugin version.
