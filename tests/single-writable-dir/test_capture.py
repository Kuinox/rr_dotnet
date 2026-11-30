"""Linux integration: `python3 -B -m unittest discover -s tests/single-writable-dir -v`.

Requires Landlock, the .NET 10 SDK on PATH and the published dist/ weaver.
The SDK builds the target *before* confinement. No compiler or simulated
recorder is involved in the capture. This is a write-path test, not an
adversarial sandbox (e.g. Landlock does not mediate chmod).
"""
import contextlib
import ctypes
import errno
import hashlib
import os
from pathlib import Path
import platform
import shutil
import sqlite3
import stat
import struct
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CLI = ROOT / 'cli/rr-dotnet'
LIBC = ctypes.CDLL(None, use_errno=True)


def checked(value):
    if value < 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))
    return value


def restrict(output, abi):
    # linux/landlock.h: WRITE_FILE, REMOVE_*, MAKE_*; REFER since ABI 2,
    # TRUNCATE since ABI 3. Leave read/execute unhandled everywhere.
    rights = (1 << 1) | sum(1 << bit for bit in range(4, 13))
    if abi >= 2:
        rights |= 1 << 13
    if abi >= 3:
        rights |= 1 << 14
    rules = checked(LIBC.syscall(444, struct.pack('=Q', rights), 8, 0))
    parent = os.open(output, os.O_PATH | os.O_DIRECTORY)
    try:
        checked(LIBC.syscall(445, rules, 1, struct.pack('=Qi', rights, parent), 0))
        checked(LIBC.prctl(38, 1, 0, 0, 0))  # PR_SET_NO_NEW_PRIVS
        checked(LIBC.syscall(446, rules, 0))
    finally:
        os.close(parent)
        os.close(rules)


def snapshot(app):
    return {p.relative_to(app): (stat.S_IMODE(p.stat().st_mode),
                                  hashlib.sha256(p.read_bytes()).digest() if p.is_file() else None)
            for p in [app, *app.rglob('*')]}


class SingleWritableCapture(unittest.TestCase):
    def test_prebuilt_managed_capture(self):
        if sys.platform != 'linux' or platform.machine() not in ('x86_64', 'aarch64'):
            self.skipTest('Landlock launcher requires Linux x86-64 or arm64')
        abi = LIBC.syscall(444, 0, 0, 1)  # LANDLOCK_CREATE_RULESET_VERSION
        if abi == -1 and ctypes.get_errno() in (errno.ENOSYS, errno.EOPNOTSUPP, errno.EPERM):
            self.skipTest('Landlock unavailable or blocked by container policy')
        self.assertGreaterEqual(abi, 1)
        if not shutil.which('dotnet'):
            self.skipTest('put .NET 10 SDK on PATH')
        with tempfile.TemporaryDirectory(prefix='rr-single-') as d:
            base = Path(d).resolve()
            src = base / 'src'
            src.mkdir()
            for name in ('Probe.csproj', 'Program.cs'):
                shutil.copy(HERE / name, src / name)
            config = src / 'NuGet.Config'
            config.write_text('<configuration><packageSources><clear/></packageSources></configuration>')
            app = base / 'prebuilt'
            env = dict(os.environ, DOTNET_CLI_HOME=str(base / 'sdk-home'),
                       DOTNET_CLI_TELEMETRY_OPTOUT='1', DOTNET_NOLOGO='1')
            built = subprocess.run(['dotnet', 'build', str(src / 'Probe.csproj'), '--disable-build-servers',
                                    '--configfile', str(config), '-o', str(app)], cwd=ROOT, env=env,
                                   capture_output=True, text=True, timeout=120)
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            for p in app.iterdir():
                p.chmod(0o444)
            app.chmod(0o555)
            try:
                self.check_capture(base, app, abi, env)
            finally:
                app.chmod(0o755)  # allow TemporaryDirectory cleanup

    def check_capture(self, base, app, abi, env):
        before = snapshot(app)
        output = base / 'mount'
        output.mkdir()
        # `base` is writable by ordinary DAC. Prove our kernel restriction
        # really denies writes there while allowing them on the output mount.
        def confined():
            restrict(output, abi)

        probe = """import sys
from pathlib import Path
try: Path('forbidden').touch()
except PermissionError: pass
else: sys.exit('Landlock negative control could create file')
p = Path('mount/allowed'); p.touch(); p.unlink()
"""
        subprocess.run([sys.executable, '-B', '-c', probe], cwd=base, preexec_fn=confined, check=True)
        bundle = output / 'new'
        self.assertFalse(bundle.exists())  # --out creates a bundle below the writable mount
        (base / 'probe-relative.txt').write_text('caller cwd')
        keys = ('HOME TMPDIR TMP TEMP XDG_CACHE_HOME XDG_CONFIG_HOME XDG_DATA_HOME XDG_RUNTIME_DIR '
                'XDG_STATE_HOME DOTNET_CLI_HOME DOTNET_BUNDLE_EXTRACT_BASE_DIR NUGET_PACKAGES '
                'NUGET_HTTP_CACHE_PATH NUGET_PLUGINS_CACHE_PATH NUGET_SCRATCH RR_TMPDIR _RR_TRACE_DIR '
                'SQLITE_TMPDIR').split()
        for key in keys:
            env[key] = str(base)
        env.pop('PYTHONDONTWRITEBYTECODE', None)
        # Make an erroneous bytecode write observable even under Landlock.
        cache = output / 'bytecode-canary'
        env['PYTHONPYCACHEPREFIX'] = str(cache)
        # CPython itself can cache startup modules before the CLI's first
        # instruction. Warm those only; additional imports must not write.
        subprocess.run(['python3', '-c', 'pass'], env=env, cwd=base, check=True)
        cached = set(cache.rglob('*.pyc'))
        run = subprocess.run([str(CLI), 'record', '--single-writable-dir', '--managed-only',
                              '--out', str(bundle), str(app / 'Probe.dll'), *keys], cwd=base,
                             env=env, preexec_fn=confined, capture_output=True, text=True, timeout=90)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        fields = dict(line.split('=', 1) for line in run.stdout.splitlines() if '=' in line)
        for key in ['TEMPFILE', *keys]:
            self.assertTrue(Path(fields[key]).resolve().is_relative_to(bundle), (key, fields[key]))
        self.assertEqual(Path(fields['CWD']), base)
        self.assertEqual(fields['RELATIVE'], 'caller cwd')
        self.assertEqual(before, snapshot(app))
        self.assertEqual(set(cache.rglob('*.pyc')), cached)
        self.assertFalse(list(bundle.rglob('__pycache__')))
        with (bundle / 'hits.jsonl').open() as hits:
            count = sum(1 for _ in hits)
        self.assertGreater(count, 0)
        with contextlib.closing(sqlite3.connect((bundle / 'history.sqlite').as_uri() + '?mode=ro', uri=True)) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM hits').fetchone()[0], count)
            self.assertGreater(db.execute("SELECT count(*) FROM hits WHERE file LIKE '%Program.cs' "
                                          "AND method LIKE '%Main%' AND event IS NULL").fetchone()[0], 0)


if __name__ == '__main__':
    unittest.main()
