"""Opt-in Linux/amd64 MI wire check: python3 tests/real-gdb/smoke.py (gdb on PATH).
No inferior runs: /bin/true supplies ELF architecture only. The only remote
peer is an in-process, read-only RSP model, not rr or gdbserver.
"""
import os
import re
import socket
import subprocess
from concurrent.futures import ThreadPoolExecutor


TID = 'p2a.2b'  # pid 42, LWP 43, both different from the GDB thread id
EVENT = b'Completed event: 98765\n'.hex()


def reply(packet):
    if packet.startswith('qSupported'):
        return 'PacketSize=4000;multiprocess+'
    if packet.startswith('H') or packet in ('!', 'D;2a'):
        return 'OK'
    if packet == '?':
        return f'T05thread:{TID};'
    if packet == 'qC':
        return 'QC' + TID
    if packet == 'qfThreadInfo':
        return 'm' + TID
    if packet == 'qsThreadInfo':
        return 'l'
    if packet.startswith('qAttached'):
        return '1'
    if packet == 'g':
        return '00' * 536  # amd64 general purpose, x87 and SSE register file
    if packet.startswith('m'):
        addr, size = (int(x, 16) for x in packet[1:].split(','))
        if not (0x1200 <= addr and addr + size <= 0x1300):
            return 'E01'  # unmapped, including dynamic linker and unwind queries
        return bytes((addr + i) % 256 for i in range(size)).hex()
    if packet == 'qRRCmd:when:-1':
        return EVENT
    return ''  # unsupported RSP query


def serve(listener):
    conn, _ = listener.accept()
    with conn, conn.makefile('rb') as stream:
        conn.settimeout(10)
        while (c := stream.read(1)):
            if c != b'$':
                continue  # ack or nack
            data = bytearray()
            while (c := stream.read(1)) != b'#':
                if not c or len(data) >= 16384:
                    raise ValueError('truncated or oversized RSP packet')
                data.extend(c)
            if int(stream.read(2), 16) != sum(data) % 256:
                raise ValueError('bad checksum')
            out = reply(data.decode()).encode()
            conn.sendall(b'+$' + out + b'#%02x' % (sum(out) % 256))


def main():
    with socket.socket() as listener, ThreadPoolExecutor(1) as pool:
        listener.bind(('127.0.0.1', 0))
        listener.listen(1)
        listener.settimeout(10)
        server = pool.submit(serve, listener)
        commands = ['-gdb-set pagination off', '-gdb-set confirm off', '-gdb-set sysroot /',
                    f'-target-select extended-remote 127.0.0.1:{listener.getsockname()[1]}',
                    '-list-thread-groups', '-thread-info', '-data-read-memory-bytes 0x1234 4',
                    '-interpreter-exec console "maint packet qRRCmd:when:-1"', '-gdb-exit']
        proc = subprocess.run(['gdb', '--nx', '--quiet', '-l', '10000', '--interpreter=mi2', '--', '/bin/true'],
                              input=''.join(f'{i}{cmd}\n' for i, cmd in enumerate(commands, 1)),
                              capture_output=True, text=True, timeout=20,
                              env={**os.environ, 'LC_ALL': 'C', 'DEBUGINFOD_URLS': ''})
        print(proc.stdout, end='')
        if proc.stderr:
            print(proc.stderr, end='')
        proc.check_returncode()
        server.result()
    for pattern in [r'^4\^connected', r'^5\^done,groups=.*pid="42"',
                    r'^6\^done,threads=.*target-id="(?:Thread 42\.43|[^"]*LWP 43\b[^"]*)"',
                    r'^7\^done,memory=\[\{begin="0x0*1234".*contents="34353637"',
                    r'^~"received: \\"' + EVENT + r'\\"\\n"$', r'^8\^done']:
        if not re.search(pattern, proc.stdout, re.MULTILINE):
            raise AssertionError(f'Missing MI record: {pattern}')


if __name__ == '__main__':
    main()
