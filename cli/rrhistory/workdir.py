"""Set conventional writable locations for this CLI process and its children."""
import os
from pathlib import Path
import tempfile


def configure(path) -> None:
    """Route this process and subsequent children into a private session directory.

    Accepts a str or PathLike. The parent must exist. The caller owns cleanup;
    settings are process-wide and aren't restored. Call once per CLI process.
    Does not change cwd, PATH or DOTNET_ROOT, and is not a filesystem sandbox.
    """
    root = Path(path).resolve()
    root.mkdir(mode=0o700, exist_ok=True)
    paths = {
        'tmp': 'TMPDIR TMP TEMP SQLITE_TMPDIR RR_TMPDIR DOTNET_PerfMapJitDumpPath',
        'home': 'HOME DOTNET_CLI_HOME',
        'config': 'XDG_CONFIG_HOME', 'data': 'XDG_DATA_HOME',
        'state': 'XDG_STATE_HOME', 'cache': 'XDG_CACHE_HOME',
        'run': 'XDG_RUNTIME_DIR', 'rr': '_RR_TRACE_DIR',
        'packages': 'NUGET_PACKAGES', 'nuget-http': 'NUGET_HTTP_CACHE_PATH',
        'nuget-plugins': 'NUGET_PLUGINS_CACHE_PATH', 'nuget-tmp': 'NUGET_SCRATCH',
        'extract': 'DOTNET_BUNDLE_EXTRACT_BASE_DIR',
    }
    for dirname, keys in paths.items():
        path = root / dirname
        path.mkdir(mode=0o700, exist_ok=True)
        os.environ.update((key, str(path)) for key in keys.split())
    # tempfile may already have cached /tmp while creating the session itself.
    tempfile.tempdir = str(root / 'tmp')
    os.environ.update({
        '_RR_CPU_LOCK_FILE': str(root / 'rr' / 'cpu_lock'),
        'DOTNET_CLI_TELEMETRY_OPTOUT': '1', 'DOTNET_NOLOGO': '1',
        'DOTNET_GENERATE_ASPNET_CERTIFICATE': 'false', 'PYTHONDONTWRITEBYTECODE': '1',
    })
