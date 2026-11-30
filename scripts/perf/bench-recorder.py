#!/usr/bin/env python3
"""Compare two History.cs implementations using the exact same woven IL, on Linux.

Example: python3 scripts/perf/bench-recorder.py --baseline HEAD --pairs 8
Only History.cs comes from --baseline. Builds and JIT run locally; each fresh
process writes a fresh JSONL to --history-dir (default /dev/shm). No rr or stacks.
"""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import shutil
from statistics import median
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
REC = Path('src/RrDotNet.Recorder')
WEAVER = Path('src/RrDotNet.Instrument')
HISTORY = REC / 'History.cs'
WARM = 256  # Must match fixture/Program.cs


def output(*args, cwd=ROOT, env=None):
    return subprocess.check_output(args, cwd=cwd, env=env, text=True).strip()


def check_file(path, iterations, expected_pid):
    offsets = Counter()
    digest = hashlib.sha256()
    saw_snapshot = False
    with path.open('rb') as f:
        for line in f:
            r = json.loads(line)
            if not (line.endswith(b'\n') and r.pop('osThread') == expected_pid and r['thread'] == 1
                    and 'Workload::Update(' in r['method'] and r['line'] > 0 and r['ilOffset'] >= 0):
                raise ValueError(f'invalid hit: {r}')
            offsets[r['ilOffset']] += 1
            v = r['values']
            if (v.get('tick') == '2' and v.get('price') == '15838' and v.get('active') == 'false'
                    and v.get('venue') == 'north\nα' and v.get('delta') == '1977.75'
                    and v.get('quantity') == '3' and v.get('lane') == 'n'):
                saw_snapshot = True
            # Ignore input serialization details (escaping and object member order), not values.
            digest.update(json.dumps(r, sort_keys=True, separators=(',', ':')).encode() + b'\n')
    if len(offsets) < 5 or set(offsets.values()) != {iterations + WARM} or not saw_snapshot:
        raise ValueError(f'missing sequence points or locals: {offsets=}, {saw_snapshot=}')
    return len(offsets) * iterations, digest.hexdigest()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--baseline', default='HEAD')
    p.add_argument('--pairs', type=int, default=8)
    p.add_argument('--iterations', type=int, default=7000)
    p.add_argument('--history-dir', type=Path, default=Path('/dev/shm'))
    a = p.parse_args()
    if a.pairs < 1 or a.iterations < 3:
        p.error('need at least one pair and three iterations')
    rev = output('git', 'rev-parse', '--verify', a.baseline + '^{commit}')
    source = subprocess.check_output(['git', 'show', f'{rev}:{HISTORY}'], cwd=ROOT)
    current = (ROOT / HISTORY).read_bytes()
    print('baseline', rev, output('git', 'rev-parse', f'{rev}:{HISTORY}'), 'candidate', output('git', 'hash-object', str(HISTORY)), flush=True)
    if source == current:
        print('WARNING: identical History.cs implementations (control run)', flush=True)
    env = {**os.environ, 'DOTNET_TieredCompilation': '0', 'DOTNET_CLI_TELEMETRY_OPTOUT': '1', 'RR_DOTNET_STACKS': '0'}
    env.pop('RR_DOTNET_HISTORY', None)
    with tempfile.TemporaryDirectory(dir='/tmp') as tmp, tempfile.TemporaryDirectory(dir=a.history_dir) as hist:
        work = Path(tmp)
        shutil.copy(ROOT / 'global.json', work)
        copy = lambda src, dst: shutil.copytree(src, dst, ignore=shutil.ignore_patterns('bin', 'obj'))
        copy(ROOT / REC, work / REC)
        copy(ROOT / WEAVER, work / WEAVER)
        copy(Path(__file__).parent / 'fixture', work / 'fixture')
        recorder = work / REC / 'bin/Release/net10.0/RrDotNet.Recorder.dll'

        def build(project):
            subprocess.run(['dotnet', 'build', project, '-c', 'Release', '-p:NuGetAudit=false',
                            '-p:UseSharedCompilation=false', '--nologo', '-v:q'], check=True, cwd=work, env=env)

        # Build the CLI with baseline first, then weave exactly once. The CLI's output
        # references the same recorder assembly identity in both variants.
        (work / HISTORY).write_bytes(source)
        build(WEAVER)
        build('fixture')
        appdir = work / 'fixture/bin/Release/net10.0'
        base = work / 'base'
        shutil.copytree(appdir, base)
        subprocess.run(['dotnet', work / WEAVER / 'bin/Release/net10.0/RrDotNet.Instrument.dll',
                        appdir / 'RecorderBench.dll', base / 'RecorderBench.dll', '--method', 'Workload::Update('], check=True, cwd=work, env=env)
        new = work / 'worktree'
        shutil.copytree(base, new)
        (work / HISTORY).write_bytes(current)
        build(REC)
        shutil.copyfile(recorder, new / recorder.name)
        if source != current and (base / recorder.name).read_bytes() == (new / recorder.name).read_bytes():
            raise RuntimeError('identical recorder binaries despite source change')

        samples = {'base': [], 'worktree': []}
        expected = None
        print('SDK', output('dotnet', '--version', cwd=work), 'iterations', a.iterations, flush=True)
        for pair in range(a.pairs):
            for stage in ((base, new) if pair % 2 == 0 else (new, base)):
                history = Path(hist) / 'hits.jsonl'
                with subprocess.Popen(['dotnet', stage / 'RecorderBench.dll', str(a.iterations)], cwd=work,
                                      env={**env, 'RR_DOTNET_HISTORY': str(history)}, stdout=subprocess.PIPE, text=True) as proc:
                    stdout, _ = proc.communicate()
                    if proc.returncode:
                        raise RuntimeError(f'{stage.name} failed: {proc.returncode}')
                checksum, wall, allocated = stdout.strip().split()
                hits, digest = check_file(history, a.iterations, proc.pid)
                history.unlink()
                if expected is None:
                    expected = (checksum, hits, digest)
                if expected != (checksum, hits, digest):
                    raise ValueError(f'output mismatch: {(checksum, hits, digest)} vs {expected}')
                samples[stage.name].append((float(wall), int(allocated)))
                print(f'pair {pair+1} {stage.name}: {wall} ms, {allocated} B', flush=True)
        print(f'{hits} measured hits, canonical digest (including warmup) {digest}')
        for variant, trials in samples.items():
            ms, allocated = map(median, zip(*trials))
            print(f'{variant} median: {ms:.3f} ms, {allocated:.0f} B ({allocated/hits:.2f} B/hit)')


if __name__ == '__main__':
    main()
