"""Check a built VSIX without installing it into a user's editor."""
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

with zipfile.ZipFile(sys.argv[1]) as archive:
    for asset in ('extension.js', 'descriptor.js', 'timeline.js', 'webview.js',
                  'media/timeline.css', 'media/timeline.js', 'runtime/history.pyz',
                  'runtime/dap/RrDotNet.Dap.dll', 'runtime/dap/RrDotNet.Dap.deps.json',
                  'runtime/dap/RrDotNet.Dap.runtimeconfig.json'):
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
        adapter = runtime / 'history.pyz'
        request = json.dumps(dict(type='request', seq=1, command='initialize', arguments={})).encode()
        result = subprocess.run([sys.executable, '-I', str(adapter)], cwd=tmp,
                                input=b'Content-Length: %d\r\n\r\n' % len(request) + request,
                                check=True, capture_output=True, timeout=10)
        frames = io.BytesIO(result.stdout)
        header = frames.readline().decode().strip().split(':')
        assert header[0].lower() == 'content-length', result.stdout
        assert frames.readline() == b'\r\n'
        response = json.loads(frames.read(int(header[1])))
        assert response['success'] and response['request_seq'] == 1, response
print('Packaged CLI doctor, instrumenter startup, assets and indexed DAP handshake OK')
