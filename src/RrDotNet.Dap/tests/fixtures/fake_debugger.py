#!/usr/bin/env python3
"""Installed as rr and gdb by test_replay_e2e. No real replay or remote target."""
import json
import os
from pathlib import Path
import re
import signal
import sys
import threading


state = Path(os.environ['FAKE_STATE'])
exe = "/fake/owner's native inferior"
port_base = 32000
pid = 9876


def rr(args):
    assert args == ['replay', '-q', '-h', '127.0.0.1', '-g', args[5], '-s', '0', str(state / 'trace')], args
    port = port_base + int(args[5])
    # rr 5.9 GdbServer::activate_debugger + launch_debugger::to_shell_string.
    # stdout isn't a trusted launch announcement. No fictitious 'Process id:' line.
    print("Launch debugger with\n  'gdb' '-ex' 'target extended-remote 127.0.0.1:1' '/wrong'", flush=True)
    print(f"\a\n--------------------------------------------------\n ---> Reached target process {pid} at event {args[5]}.\n--------------------------------------------------\nLaunch debugger with\n  'gdb' '-l' '10000' '-ex' 'set sysroot /' '-ex' 'target extended-remote 127.0.0.1:{port}' '{exe}' ", file=sys.stderr, flush=True)
    signal.pause()  # adapter owns this process until seek/disconnect


def gdb(args):
    assert args == ['--nx', '--quiet', '-l', '10000', '--interpreter=mi2', '--', exe], args
    interrupted = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: interrupted.set())
    event = None
    for line in sys.stdin:
        token, cmd = re.fullmatch(r'(\d+)(-.+)', line.rstrip('\n')).groups()
        result = 'done'
        if cmd.startswith('-target-select extended-remote 127.0.0.1:'):
            event = int(cmd.rsplit(':', 1)[1]) - port_base
            result = 'connected'
        elif cmd == '-list-thread-groups':
            result += f',groups=[{{id="i1",type="process",pid="{pid}"}}]'
        elif cmd == '-thread-info':
            result += f',threads=[{{id="7",target-id="Thread 0x1 (LWP {pid})"}}],current-thread-id="7"'
        elif cmd == '-data-list-register-names':
            result += ',register-names=["rsp","rip"]'
        elif cmd == '-interpreter-exec console "maint packet qRRCmd:when:-1"':
            reply = f'Completed event: {event}\n'.encode().hex()
            print('~' + json.dumps(f'received: "{reply}"\n'))
        elif cmd == '-interpreter-exec console "info proc mappings"':
            print('~' + json.dumps('Start Addr End Addr Size Offset Perms objfile\n'))
        elif cmd in ('-exec-next-instruction', '-exec-continue --reverse', '-exec-continue'):
            print(token + '^running\n*running,thread-id="all"', flush=True)
            stop = 'reason="end-stepping-range"'
            if cmd == '-exec-continue':
                (state / 'running').touch()  # safe to send pause now
                assert interrupted.wait(10), 'GDB never received SIGINT'
                stop = 'reason="signal-received",signal-name="SIGINT"'
            event += -1 if cmd.endswith('--reverse') else 1
            print(f'*stopped,{stop},thread-id="7"', flush=True)
            continue
        elif cmd not in ('-gdb-set pagination off', '-gdb-set confirm off', '-gdb-set sysroot /', '-thread-select 7'):
            result = 'error,msg=' + json.dumps('Unexpected fake GDB command: ' + cmd)
        print(token + '^' + result, flush=True)


(rr if Path(sys.argv[0]).name == 'rr' else gdb)(sys.argv[1:])
