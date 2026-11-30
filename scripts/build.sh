#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
for project in RrDotNet.Instrument RrDotNet.Dap; do
  dotnet publish "src/$project/$project.csproj" -c Release -o "$PWD/dist/$project" --nologo
done
printf 'Ready: %s/cli/rr-dotnet\n' "$PWD"
