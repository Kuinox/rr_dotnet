"""Check a built VSIX without installing it into a user's editor."""
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

def check_initialize(command, cwd, env=None):
    request = json.dumps(dict(type='request', seq=1, command='initialize', arguments={})).encode()
    result = subprocess.run(command, cwd=cwd, env=env,
                            input=b'Content-Length: %d\r\n\r\n' % len(request) + request,
                            check=True, capture_output=True, timeout=10)
    frames = io.BytesIO(result.stdout)
    header = frames.readline().decode().strip().split(':')
    assert header[0].lower() == 'content-length', result.stdout
    assert frames.readline() == b'\r\n'
    response = json.loads(frames.read(int(header[1])))
    assert (response['type'], response['command'], response['success'], response['request_seq']) == (
        'response', 'initialize', True, 1), response


with zipfile.ZipFile(sys.argv[1]) as archive:
    for asset in ('extension.js', 'descriptor.js', 'timeline.js', 'webview.js',
                  'media/timeline.css', 'media/timeline.js', 'runtime/history.pyz', 'remote.js', 'runtime/remote.pyz',
                  'runtime/dap/RrDotNet.Dap.dll', 'runtime/dap/RrDotNet.Dap.deps.json',
                  'runtime/dap/RrDotNet.Dap.runtimeconfig.json', 'runtime/cli/rrhistory/remote.py'):
        assert archive.getinfo('extension/' + asset).file_size, asset
    with tempfile.TemporaryDirectory(prefix='relocated history ') as tmp:
        for name in archive.namelist():
            if name.startswith('extension/runtime/'):
                archive.extract(name, tmp)
        runtime = Path(tmp) / 'extension/runtime'
        cli = runtime / 'cli/rr-dotnet'
        report = subprocess.run([sys.executable, str(cli), 'doctor'], cwd=tmp,
                                check=True, capture_output=True, timeout=40)
        builds = json.loads(report.stdout)['builds']
        assert builds['RrDotNet.Instrument'] and builds['RrDotNet.Dap'], builds
        assert (cli.parent / 'rrhistory/report.html').stat().st_size > 0
        instrument = runtime / 'dist/RrDotNet.Instrument/RrDotNet.Instrument.dll'
        usage = subprocess.run(['dotnet', str(instrument)], cwd=tmp, capture_output=True, timeout=15)
        assert usage.returncode == 2 and b'Usage: RrDotNet.Instrument' in usage.stderr, usage
        check_initialize([sys.executable, '-I', str(runtime / 'history.pyz')], tmp)

        # No Docker daemon, socket or credentials: only this executable is on PATH.
        fake = Path(tmp) / 'bin/docker'
        fake.parent.mkdir()
        marker = Path(tmp) / 'docker-invoked'
        expected = ['exec', '-i', 'test-container', str(cli), 'dap']
        fake.write_text(f'#!{sys.executable}\nimport os, sys\n'
                        f'if sys.argv[1:] != {expected!r}:\n'
                        '    sys.exit("unexpected docker arguments: " + repr(sys.argv[1:]))\n'
                        f'open({str(marker)!r}, "x").close()\n'
                        f'os.execv(sys.executable, [sys.executable, {str(cli)!r}, "dap"])\n')
        fake.chmod(0o700)
        check_initialize([sys.executable, '-I', str(runtime / 'remote.pyz'), '--transport', 'docker',
                          '--target', 'test-container', '--cli', str(cli)], tmp,
                         dict(os.environ, PATH=str(fake.parent), PYTHONPATH='', PYTHONNOUSERSITE='1'))
        assert marker.is_file(), 'initialize bypassed the fake docker transport'
print('Packaged CLI doctor, instrumenter startup, assets and indexed/forwarded DAP handshakes OK')
