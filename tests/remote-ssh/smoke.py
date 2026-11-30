#!/usr/bin/env python3
"""Exercise the CLI remote bridge using real OpenSSH and a temporary loopback SSH server."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import sys
import tempfile

import asyncssh

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / 'cli/rr-dotnet'
sys.path.insert(0, str(CLI.parent))
from rrhistory.store import build_index


async def exercise(root, with_work_dir=True):
    ssh = shutil.which('ssh')
    if not ssh:
        raise RuntimeError('OpenSSH client is required')
    client_key, host_key, wrong_key = [asyncssh.generate_private_key('ssh-ed25519') for _ in range(3)]
    ident = root / 'identity'
    ident.write_bytes(client_key.export_private_key('openssh'))
    ident.chmod(0o600)
    alias = 'rr-loopback'
    calls = []
    errors = []
    scratch = root / "remote work's dir"
    scratch.mkdir()
    # Install a separate CLI copy at a path which exercises shell quoting.
    remote_cli = root / "remote install's cli" / 'rr-dotnet'
    shutil.copytree(CLI.parent, remote_cli.parent, ignore=shutil.ignore_patterns('__pycache__'))
    def row(n):
        return dict(file='/build/Fixture.cs', line=[10, 20, 10][n], method='M', values={'value': ['first','SSH ♥','last'][n]}, thread=7)
    raw = scratch / 'hits.jsonl'
    raw.write_text(''.join(json.dumps(row(n))+'\n' for n in range(3)), encoding='utf8')
    db = scratch / 'session.sqlite'
    build_index(raw, db)

    class KeyOnly(asyncssh.SSHServer):
        def begin_auth(self, username): return True
        def public_key_auth_supported(self): return True
        def validate_public_key(self, username, key):
            return username == 'rrtest' and key == client_key.convert_to_public()

    # Use the usual remote non-login shell behavior, but only for the expected
    # command from this test's authenticated client. No arbitrary remote shell.
    scratch_args = ['--work-dir', str(scratch)] if with_work_dir else []
    expected = 'exec ' + shlex.join([str(remote_cli), 'dap', *scratch_args])
    async def serve(chan):
        child = None
        pumps = []
        try:
            calls.append(chan.command)
            if chan.get_terminal_type() or chan.command != expected:
                raise ValueError(f'unexpected remote command or PTY: {chan.command!r}')
            child = await asyncio.create_subprocess_exec('/bin/sh', '-c', chan.command,
                    cwd=root, env={'HOME': str(root), 'PATH': os.defpath, 'LANG': 'C.UTF-8'},
                    stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            async def pump(src, dst, close=False):
                while chunk := await src.read(65536):
                    dst.write(chunk)
                    await dst.drain()
                if close:
                    dst.close()
            pumps = [asyncio.create_task(pump(chan.stdin, child.stdin, True)),
                     asyncio.create_task(pump(child.stdout, chan.stdout)),
                     asyncio.create_task(pump(child.stderr, chan.stderr))]
            status = await child.wait()
            await asyncio.gather(*pumps[1:])
            chan.exit(status)
        except Exception as e:
            errors.append(str(e))
            chan.stderr.write((str(e)+'\n').encode())
            chan.exit(1)
        finally:
            for task in pumps: task.cancel()
            await asyncio.gather(*pumps, return_exceptions=True)
            if child and child.returncode is None:
                child.kill()
                await child.wait()

    async with await asyncssh.create_server(KeyOnly, '127.0.0.1', 0, server_host_keys=[host_key],
                process_factory=serve, encoding=None, allow_pty=False) as server:
        port = server.get_port()
        known, config = root/'known_hosts', root/'ssh_config'
        def pin(key):
            known.write_bytes(f'[127.0.0.1]:{port} '.encode() + key.export_public_key('openssh'))
        pin(host_key)
        config.write_text(f'''Host {alias}
  HostName 127.0.0.1
  Port {port}
  User rrtest
  IdentityFile "{ident}"
  IdentitiesOnly yes
  IdentityAgent none
  BatchMode yes
  StrictHostKeyChecking yes
  UpdateHostKeys no
  GlobalKnownHostsFile /dev/null
  UserKnownHostsFile "{known}"
  ConnectTimeout 5
''')
        # The CLI invokes ssh from PATH. Inject only -F; no ssh traffic or DAP
        # frames are mocked. Do not use or write the caller's ~/.ssh config.
        bindir = root/'bin'; bindir.mkdir()
        wrapper = bindir/'ssh'
        wrapper.write_text(f'#!/bin/sh\nexec {shlex.quote(ssh)} -F {shlex.quote(str(config))} "$@"\n')
        wrapper.chmod(0o700)
        async def start():
            return await asyncio.create_subprocess_exec(str(CLI), 'remote', '--transport', 'ssh', '--target', alias,
                    '--cli', str(remote_cli), *scratch_args,
                    cwd=root, env={'HOME': str(root), 'PATH': str(bindir)+':'+os.defpath, 'LANG':'C.UTF-8'},
                    stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        client = await start()
        seq = 0
        async def receive():
            try:
                header = await client.stdout.readuntil(b'\r\n\r\n')
            except asyncio.IncompleteReadError as e:
                raise RuntimeError(f'bridge closed: {(await client.stderr.read()).decode(errors="replace")}') from e
            size = int(re.fullmatch(rb'Content-Length: (\d+)\r\n\r\n', header).group(1))
            return json.loads(await client.stdout.readexactly(size))
        async def req(command, **args):
            nonlocal seq
            seq += 1
            data = json.dumps(dict(type='request', seq=seq, command=command, arguments=args),ensure_ascii=False).encode()
            client.stdin.write(f'Content-Length: {len(data)}\r\n\r\n'.encode()+data)
            await client.stdin.drain()
            r = await receive()
            assert (r['type'], r['request_seq'], r['command'], r['success']) == ('response',seq,command,True), r
            return r.get('body', {})
        async def event(name):
            msg = await receive()
            assert msg.get('event') == name, msg
            return msg.get('body', {})
        try:
            assert (await req('initialize', adapterID='rr-dotnet'))['supportsStepBack']
            # --work-dir is explicitly a private session scratch parent, not a cwd.
            if with_work_dir:
                (session_dir,) = scratch.glob('.rr-dap-*')
                assert (session_dir.stat().st_mode & 0o777) == 0o700
            await req('launch', history=str(db), sourceFileMap={'/build':'/client/src'})
            await event('initialized')
            (bp,) = (await req('setBreakpoints',source={'path':'/client/src/Fixture.cs'},breakpoints=[{'line':20}]))['breakpoints']
            assert bp['verified'], bp
            await req('configurationDone'); assert (await event('stopped'))['reason'] == 'entry'
            await req('continue',threadId=7); assert (await event('stopped'))['hitBreakpointIds'] == [bp['id']]
            (frame,) = (await req('stackTrace',threadId=7))['stackFrames']
            assert (frame['source']['path'],frame['line']) == ('/client/src/Fixture.cs',20)
            assert (await req('evaluate',frameId=frame['id'],expression='value'))['result'] == 'SSH ♥'
            await req('rr/seek',id=3); await event('stopped')
            await req('reverseContinue',threadId=7); assert (await event('stopped'))['hitBreakpointIds'] == [bp['id']]
            assert (await req('rr/timeline'))['currentId'] == 2
            await req('disconnect'); await event('terminated')
            client.stdin.close()
            assert await client.wait() == 0, await client.stderr.read()
            if with_work_dir:
                assert not session_dir.exists(), 'session scratch left after disconnect'
        finally:
            if client.returncode is None:
                client.kill(); await client.wait()
        pin(wrong_key)
        client = await start()
        try:
            out, err = await client.communicate(b'')
            assert client.returncode != 0 and not out and b'Host key verification failed' in err, (out,err)
            assert len(calls) == 1 and not errors, (calls,errors)
        finally:
            if client.returncode is None:
                client.kill(); await client.wait()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--no-work-dir', action='store_true', help='exercise the optional work-dir omission')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='rr-ssh-') as d:
        asyncio.run(asyncio.wait_for(exercise(Path(d), not args.no_work_dir), timeout=30))
    print('PASS: indexed DAP over OpenSSH (forward/reverse breakpoint, mapped stack, Unicode value, seek, timeline, disconnect); changed server key rejected.')
