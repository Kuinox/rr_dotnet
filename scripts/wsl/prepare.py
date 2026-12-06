#!/usr/bin/env python3
"""Create a deterministic *illustrative* indexed history on a WSL-visible mount."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'cli'))
from rrhistory.store import build_index

SOURCE = '''using System;

internal static class Fixture
{
    private static void Main() {
        var label = "café 🧭"; var remaining = 2;
        again: Console.WriteLine(label);
        if (--remaining > 0) goto again;
        Console.WriteLine("done");
    }
}
'''
RECORDED = '/recorded/rr-wsl'


def manifest(directory):
    return {f: hashlib.sha256((directory / f).read_bytes()).hexdigest()
            for f in ('Fixture.cs', 'history.sqlite', 'rr-wsl.code-workspace')}


def prepare(out, distro, client_dir):
    if not out.is_absolute() or out.is_symlink():
        raise ValueError('demo output must be an absolute non-symlink path')
    workspace = {'folders': [{'path': '.'}], 'launch': {'version': '0.2.0', 'configurations': [{
        'name': 'WSL2: indexed source history demo', 'type': 'rr-dotnet', 'request': 'launch',
        'remote': {'transport': 'wsl', 'target': distro, 'cli': str(ROOT / 'cli/rr-dotnet')},
        'history': str(out / 'history.sqlite'), 'sourceFileMap': {RECORDED: client_dir}
    }]}}
    workspace_json = json.dumps(workspace, indent=2, ensure_ascii=False) + '\n'
    marker = '.rr-wsl-demo-v1.json'
    if out.exists():
        # Never overwrite an existing workspace or repair modified user files.
        try:
            if (json.loads((out / marker).read_text('utf-8')) == manifest(out)
                    and (out / 'Fixture.cs').read_text('utf-8') == SOURCE
                    and (out / 'rr-wsl.code-workspace').read_text('utf-8') == workspace_json):
                return
        except (OSError, ValueError):
            pass
        raise ValueError(f'{out} exists and is not the unchanged demo for this checkout/distro; choose a fresh -DemoDir')
    out.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix='.rr-wsl-build-', dir=out.parent))
    try:
        (stage / 'Fixture.cs').write_text(SOURCE, encoding='utf-8')
        (stage / 'rr-wsl.code-workspace').write_text(workspace_json, encoding='utf-8')
        hits = stage / 'hits.jsonl'
        with hits.open('w', encoding='utf-8') as stream:
            for line, remaining in [(6, None), (7, 2), (8, 2), (7, 1), (9, 0)]:
                values = {} if remaining is None else {'label': 'café 🧭', 'remaining': str(remaining)}
                print(json.dumps(dict(file=RECORDED+'/Fixture.cs', line=line, method='Fixture.Main',
                                      thread=7, values=values), ensure_ascii=False), file=stream)
        build_index(hits, stage / 'history.sqlite')
        hits.unlink()
        (stage / marker).write_text(json.dumps(manifest(stage), indent=2)+'\n', encoding='utf-8')
        stage.rename(out)
    finally:
        if stage.exists():
            shutil.rmtree(stage)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out', required=True, type=Path)
    p.add_argument('--distro', required=True)
    p.add_argument('--client-dir', required=True)
    args = p.parse_args()
    try:
        prepare(args.out, args.distro, args.client_dir)
    except (OSError, ValueError) as e:
        p.exit(1, f'WSL demo: {e}\n')
