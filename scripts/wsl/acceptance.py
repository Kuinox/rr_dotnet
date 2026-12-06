"""Windows-side WSL2 history DAP acceptance test (standard library only)."""
import argparse
import json
from pathlib import PureWindowsPath, PurePosixPath
import re
import subprocess
import sys
import threading


LABEL = 'café 🧭'
RECORDED = '/recorded/rr-wsl'


def require(ok, message):
    if not ok:
        raise ValueError(message)


def check_version(raw, distro):
    # WSL management commands, unlike commands run by --exec, use UTF-16LE.
    lines = raw.decode('utf-16-le').removeprefix('\ufeff').splitlines()
    versions = []
    for line in lines:
        row = line.strip().removeprefix('*').strip().rsplit(None, 2)
        if len(row) == 3 and row[0] == distro:
            versions.append(row[2])
    require(versions == ['2'], f'Expected one exact WSL2 row for {distro!r}; got versions {versions!r}')


def checked(argv, encoding='utf-8', timeout=60):
    p = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout)
    if p.returncode:
        detail = (p.stderr or p.stdout).decode(encoding, 'replace').strip()
        raise ValueError(f'{argv!r} exited {p.returncode}: {detail}')
    return p.stdout


class Dap:
    def __init__(self, process):
        self.process = process
        self.seq = 0

    def receive(self):
        stream = self.process.stdout
        remaining = 8192
        size = None
        while True:
            line = stream.readline(remaining + 1)
            remaining -= len(line)
            require(remaining >= 0 and line.endswith(b'\r\n'), 'Invalid or truncated DAP header')
            if line == b'\r\n':
                break
            name, sep, value = line[:-2].partition(b':')
            require(sep and name, 'Malformed DAP header')
            if name.lower() == b'content-length':
                require(size is None and re.fullmatch(rb'[0-9]{1,8}', value.strip()), 'Invalid DAP Content-Length')
                size = int(value)
        require(size is not None and 0 < size <= 4 * 1024 * 1024, 'Missing/out-of-range DAP Content-Length')
        data = stream.read(size)
        require(len(data) == size, 'Truncated DAP body')
        msg = json.loads(data.decode('utf-8'))
        require(isinstance(msg, dict), 'Expected a DAP object')
        return msg

    def request(self, command, **arguments):
        self.seq += 1
        data = json.dumps(dict(type='request', seq=self.seq, command=command, arguments=arguments),
                          ensure_ascii=False).encode('utf-8')
        self.process.stdin.write(f'Content-Length: {len(data)}\r\n\r\n'.encode('ascii') + data)
        self.process.stdin.flush()
        msg = self.receive()
        require(msg.get('type') == 'response' and msg.get('request_seq') == self.seq and
                msg.get('command') == command and msg.get('success') is True, f'{command}: {msg!r}')
        return msg.get('body', {})

    def event(self, name):
        msg = self.receive()
        require(msg.get('type') == 'event' and msg.get('event') == name, f'Expected {name}: {msg!r}')
        return msg.get('body', {})


def conversation(dap, demo, windows_demo):
    source = str(windows_demo / 'Fixture.cs')
    # Non-ASCII request even if all user-provided directory names are ASCII.
    dap.request('initialize', adapterID='rr-dotnet', clientName=f'WSL acceptance {LABEL}')
    dap.request('launch', history=str(demo / 'history.sqlite'), sourceFileMap={RECORDED: str(windows_demo)})
    dap.event('initialized')
    bp, = dap.request('setBreakpoints', source={'path': source}, breakpoints=[{'line': 7}])['breakpoints']
    require(bp['verified'] is True and bp['line'] == 7 and bp['source']['path'] == source,
            f'Unverified or incorrectly mapped breakpoint: {bp!r}')
    dap.request('configurationDone')
    require(dap.event('stopped')['reason'] == 'entry', 'Expected entry stop')
    for command, hit_id in [('continue', 2), ('reverseContinue', 4)]:
        if command == 'reverseContinue':
            require(dap.request('rr/seek', id=5)['currentId'] == 5, 'Failed to seek to hit 5')
            require(dap.event('stopped')['reason'] == 'goto', 'Missing seek stop')
        dap.request(command, threadId=7)
        stop = dap.event('stopped')
        require(stop['threadId'] == 7 and stop['reason'] == 'breakpoint' and bp['id'] in stop['hitBreakpointIds'],
                f'{command}: wrong stop: {stop!r}')
        frame = dap.request('stackTrace', threadId=7)['stackFrames'][0]
        require(frame['source']['path'] == source and frame['line'] == 7, f'{command}: wrong source: {frame!r}')
        value = dap.request('evaluate', expression='label', frameId=frame['id'])['result']
        require(value == LABEL, f'{command}: wrong label: {value!r}')
        page = dap.request('rr/timeline')
        hits = page['hits']
        require(page['currentId'] == hit_id and page['hasMore'] is False and
                [h['id'] for h in hits] == [1, 2, 3, 4, 5] and [h['line'] for h in hits] == [6, 7, 8, 7, 9] and
                hits[hit_id - 1]['values']['label'] == LABEL, f'{command}: wrong timeline: {page!r}')
    dap.request('disconnect')
    dap.event('terminated')


def test_dap(argv, demo, windows_demo):
    # Windows anonymous pipes cannot be select()ed. Bound the whole exchange,
    # including stalled writes, stderr (inherited), and adapter shutdown.
    proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    errors = []

    def exchange():
        try:
            conversation(Dap(proc), demo, windows_demo)
        except Exception as exc:
            errors.append(exc)
        finally:
            proc.stdin.close()
            proc.stdout.close()

    worker = threading.Thread(target=exchange, daemon=True)
    try:
        worker.start()
        worker.join(60)
        require(not worker.is_alive(), 'DAP exchange timed out after 60 seconds')
        if errors:
            raise errors[0]
        require(proc.wait(timeout=10) == 0, f'DAP exited {proc.returncode}')
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)


class ProbeFailure(ValueError):
    pass


def run(distro, repo, demo_dir, probe_rr=False, *, wsl='wsl.exe'):
    require(distro and not distro.startswith('-') and not any(c in distro for c in '\0\r\n'), 'Invalid distro name')
    for path in (repo, demo_dir):
        require(PureWindowsPath(path).is_absolute(), f'Expected absolute Windows path: {path!r}')
    check_version(checked([wsl, '--list', '--verbose'], 'utf-16-le'), distro)
    base = [wsl, '-d', distro, '--exec']

    def translate(path):
        out = checked([*base, 'wslpath', '-a', '-u', str(path)]).decode('utf-8').rstrip('\r\n')
        require(out.startswith('/') and not any(c in out for c in '\0\r\n'), f'Invalid wslpath output: {out!r}')
        return PurePosixPath(out)

    linux_repo, demo = translate(repo), translate(demo_dir)
    # Match the VS Code transport: exercise execute permission and the LF shebang.
    cli = [*base, str(linux_repo / 'cli/rr-dotnet')]
    checked([*base, 'python3', str(linux_repo / 'scripts/wsl/prepare.py'), '--out', str(demo),
             '--distro', distro, '--client-dir', str(PureWindowsPath(demo_dir))])
    test_dap([*cli, 'dap'], demo, PureWindowsPath(demo_dir))
    print('PASS: WSL2 history DAP (forward hit 2, reverse hit 4, Windows source map, Unicode label)')
    if probe_rr:
        try:
            report = json.loads(checked([*cli, 'doctor', '--probe-rr'], timeout=120))
            require(report['rrProbe']['ok'] is True, f'Negative rr probe: {report!r}')
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
            raise ProbeFailure(f'rr probe failed: {exc}') from exc
        print('PASS: rr record/replay probe')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--distro', required=True)
    parser.add_argument('--repo', required=True, metavar='WINDOWS_ABSOLUTE')
    parser.add_argument('--demo-dir', required=True, metavar='WINDOWS_ABSOLUTE')
    parser.add_argument('--probe-rr', action='store_true')
    args = parser.parse_args()
    try:
        run(args.distro, args.repo, args.demo_dir, args.probe_rr)
    except ProbeFailure as exc:
        print(exc, file=sys.stderr)
        return 3
    except (OSError, ValueError, KeyError, IndexError, TypeError, subprocess.SubprocessError) as exc:
        print(f'WSL acceptance failed: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
