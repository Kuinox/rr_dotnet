"""Exercise the VS indexed launch payload against the real CLI over binary stdio."""
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
CLI = ROOT.parents[1] / 'cli' / 'rr-dotnet'


class IndexedLaunchTest(unittest.TestCase):
    def test_history_launch(self):
        with tempfile.TemporaryDirectory(prefix='vs indexed ') as tmp:
            bundle = Path(tmp).resolve()
            hit = dict(file='Hello.cs', line=42, method='Tick', thread=7, osThread=71, values={'x': '25'})
            (bundle / 'hits.jsonl').write_text(json.dumps(hit) + '\n')
            subprocess.run([sys.executable, CLI, 'index', bundle, '--managed-only'], check=True, timeout=10)
            launch = json.loads((ROOT / 'launch.local.json').read_text())
            launch['history'] = str(bundle / 'history.sqlite')
            requests = [('initialize', {'adapterID': 'rr-dotnet'}), ('launch', launch),
                        ('configurationDone', {}), ('threads', {}), ('stackTrace', {'threadId': 7}),
                        ('disconnect', {})]
            wire = bytearray()
            for seq, (command, args) in enumerate(requests, 1):
                payload = json.dumps(dict(seq=seq, type='request', command=command, arguments=args)).encode()
                wire.extend(b'Content-Length: %d\r\n\r\n' % len(payload) + payload)
            result = subprocess.run([sys.executable, CLI, 'dap'], input=wire, stdout=subprocess.PIPE, timeout=10, check=True)
            stream = io.BytesIO(result.stdout)
            messages = []
            while header := stream.readline():
                self.assertTrue(header.lower().startswith(b'content-length:'))
                self.assertEqual(stream.readline(), b'\r\n')
                messages.append(json.loads(stream.read(int(header.split(b':')[1]))))
            responses = [m for m in messages if m['type'] == 'response']
            self.assertEqual([(m['request_seq'], m['command'], m['success']) for m in responses],
                             [(i, c, True) for i, (c, _) in enumerate(requests, 1)], responses)
            self.assertTrue(any(m.get('event') == 'stopped' and m['body']['reason'] == 'entry' for m in messages))
            self.assertEqual(responses[3]['body']['threads'][0]['id'], 7)
            frame = responses[4]['body']['stackFrames'][0]
            self.assertEqual(frame['line'], 42)
            self.assertEqual(frame['source']['name'], 'Hello.cs')


if __name__ == '__main__':
    unittest.main()
