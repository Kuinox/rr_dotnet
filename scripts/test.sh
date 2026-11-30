#!/usr/bin/env bash
# Offline replay/protocol regression suite (NuGet restore on first run). No real rr/PMU required.
set -euo pipefail
cd "$(dirname "$0")/.."
scripts/smoke.sh --managed-only
python3 -m unittest discover -s tests -v
python3 tests/RrDotNet.Instrument.Tests/test_instrument.py -v
DAP_DLL="$PWD/dist/RrDotNet.Dap/RrDotNet.Dap.dll" python3 -m unittest discover -s src/RrDotNet.Dap/tests -v
dotnet run --project tests/transport-smoke -c Release
dotnet run --project tests/source-step-smoke -c Release
dotnet run --project tools/RrClrmdProbe/tests -c Debug
node --test vscode-extension/rr-dotnet/tests/*.test.js
python3 -m unittest discover -s integrations/visual-studio -v
