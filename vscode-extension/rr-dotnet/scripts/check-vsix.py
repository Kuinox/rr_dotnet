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
        adapter = Path(tmp) / 'history.pyz'
        adapter.write_bytes(archive.read('extension/runtime/history.pyz'))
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
print('Packaged assets and indexed DAP handshake OK')
