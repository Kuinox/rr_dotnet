"""Linux subprocess integration test with modeled rr/gdb, not a live rr replay."""
import asyncio
import json
import os
from pathlib import Path
import shutil
import signal
import sys
import tempfile
import unittest

from test_dap_wire import DLL, request


@unittest.skipUnless(sys.platform == 'linux', 'Linux replay process and signal model')
class FakeReplay(unittest.IsolatedAsyncioTestCase):
    async def test_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            trace = root / 'trace'
            trace.mkdir()
            for name in ('rr', 'gdb'):
                shutil.copyfile(Path(__file__).parent / 'fixtures/fake_debugger.py', root / name)
                (root / name).chmod(0o755)
            env = dict(os.environ, PATH=tmp + os.pathsep + os.environ['PATH'], FAKE_STATE=tmp)
            proc = await asyncio.create_subprocess_exec(os.environ.get('DOTNET', 'dotnet'), str(DLL),
                env=env, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, start_new_session=True)
            seq = 0

            async def read():
                header = await proc.stdout.readuntil(b'\r\n\r\n')
                size = int(header.decode('ascii').split(':')[1].strip())
                return json.loads(await proc.stdout.readexactly(size))

            async def send(command, *, expected_success=True, **args):
                nonlocal seq
                seq += 1
                proc.stdin.write(request(seq, command, args))
                await proc.stdin.drain()
                msg = await read()
                self.assertEqual((msg.get('request_seq'), msg.get('command')), (seq, command), msg)
                self.assertEqual(msg['success'], expected_success, msg)
                return msg.get('body', {}) if expected_success else msg['message']

            async def event(name):
                msg = await read()
                self.assertEqual((msg['type'], msg.get('event')), ('event', name), msg)
                return msg.get('body', {})

            async def exercise():
                self.assertTrue((await send('initialize', adapterID='rr-dotnet'))['supportsSteppingGranularity'])
                await event('initialized')
                await send('launch', trace=str(trace), event=3)
                tid = (await event('process'))['systemProcessId']
                self.assertEqual(tid, 9876)
                await send('configurationDone')
                self.assertEqual((await event('stopped'))['reason'], 'entry')
                self.assertEqual((await send('rr/position'))['event'], 3)
                self.assertEqual((await send('rr/seek', event=17))['event'], 17)
                self.assertEqual((await event('stopped'))['reason'], 'goto')
                threads = (await send('threads'))['threads']
                self.assertEqual([t['id'] for t in threads], [tid])
                frame, = (await send('stackTrace', threadId=tid))['stackFrames']
                scopes = (await send('scopes', frameId=frame['id']))['scopes']
                replay = next(s for s in scopes if s['name'] == 'rr replay')
                values = (await send('variables', variablesReference=replay['variablesReference']))['variables']
                values = {v['name']: v['value'] for v in values}
                self.assertEqual((values['event'], values['CLR versions']), ('17', '0'))
                for cmd, pos in [('next', 18), ('reverseContinue', 17)]:
                    await send(cmd, threadId=tid)
                    await event('continued')
                    stopped = await event('stopped')
                    self.assertEqual((stopped['reason'], stopped['threadId']), ('step', tid))
                    if cmd == 'next':
                        self.assertIn('one native instruction', stopped['description'])
                    self.assertEqual((await send('rr/position'))['event'], pos)
                    error = await send('variables', expected_success=False, variablesReference=replay['variablesReference'])
                    self.assertIn('stale', error)
                await send('continue', threadId=tid)
                await event('continued')
                while not (root / 'running').exists():
                    await asyncio.sleep(0.01)
                await send('pause', threadId=tid)
                self.assertEqual((await event('stopped'))['reason'], 'pause')
                self.assertEqual((await send('rr/position'))['event'], 18)
                await send('disconnect')
                await event('terminated')
                self.assertEqual(await proc.wait(), 0)

            try:
                await asyncio.wait_for(exercise(), timeout=30)
            finally:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)  # also clean up children after a failed assertion
                except ProcessLookupError:
                    pass
                await proc.wait()


if __name__ == '__main__':
    unittest.main()
