#requires -Version 5.1
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)] [string] $Distro,
    [string] $Repo = (Join-Path $PSScriptRoot '..\..'),
    [string] $DemoDir = (Join-Path $env:LOCALAPPDATA 'rr-dotnet\wsl-demo'),
    [string] $Python,
    [switch] $ProbeRr
)
$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT') { throw 'Run this script in Windows PowerShell, not inside the WSL distribution.' }
if (-not (Get-Command wsl.exe -CommandType Application -ErrorAction SilentlyContinue)) { throw 'wsl.exe not found. An existing WSL2 distribution is required.' }
$repoPath = (Resolve-Path -LiteralPath $Repo).ProviderPath
$demoPath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($DemoDir)
$driver = Join-Path $repoPath 'scripts\wsl\acceptance.py'
# Do not pipe DAP bytes through Windows PowerShell's native string conversion.
# The Python controller starts wsl.exe directly and owns its binary pipes.
$pyArgs = @()
if (-not $Python) {
    if (Get-Command py.exe -CommandType Application -ErrorAction SilentlyContinue) {
        $Python = 'py.exe'; $pyArgs += '-3'
    } else { $Python = 'python.exe' }
}
$py = (Get-Command -Name $Python -CommandType Application -ErrorAction Stop).Source
$pyArgs += @($driver, '--distro', $Distro, '--repo', $repoPath, '--demo-dir', $demoPath)
if ($ProbeRr) { $pyArgs += '--probe-rr' }
& $py @pyArgs
if ($LASTEXITCODE -ne 0) { throw "WSL acceptance exited with status $LASTEXITCODE" }
Write-Host ('Demo workspace: ' + (Join-Path $demoPath 'rr-wsl.code-workspace'))
