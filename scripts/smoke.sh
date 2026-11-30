#!/usr/bin/env bash
# Put an actual Debug build through staging, capture, SQLite, CLI queries and DAP.
# The default requires real rr. --managed-only is explicit and cannot certify rr.
set -euo pipefail
cd "$(dirname "$0")/.."
mode=(); case "${1:-}" in '') ;; --managed-only) mode=(--managed-only);; *) exit 2;; esac
scripts/build.sh
dotnet build samples/RrSample -c Debug --nologo
work=$(mktemp -d); trap 'rm -rf "$work"' EXIT
cli/rr-dotnet record "${mode[@]}" --out "$work/sample" samples/RrSample/bin/Debug/net10.0/RrSample.dll smoke
PYTHONPATH="$PWD/cli" python3 - "$work/sample" "${1:-}" <<'PY'
import json,subprocess,sys
from pathlib import Path
from rrhistory.dap import read_message,write_message
bundle=Path(sys.argv[1]); history=bundle/'history.sqlite'
args=['cli/rr-dotnet','query',str(history),'--file',str(Path('samples/RrSample/Program.cs').resolve()),'--line','44','--variable','input']
rows=list(map(json.loads,subprocess.check_output(args,text=True).splitlines()))
assert [r['values']['input'] for r in rows]==['3','5','8','13'],rows
if not sys.argv[2]: assert all(type(r['event']) is int for r in rows),rows
with subprocess.Popen(['cli/rr-dotnet','dap'],stdin=subprocess.PIPE,stdout=subprocess.PIPE) as p:
    def req(seq,command,**kw):
        write_message(p.stdin,dict(type='request',seq=seq,command=command,arguments=kw))
        while True:
            m=read_message(p.stdout); assert m,command
            if m['type']=='response' and m['request_seq']==seq:
                assert m['success'],m
                return m.get('body',{})
    req(1,'initialize');req(2,'launch',history=str(history));req(3,'configurationDone'); req(4,'rr/seek',id=rows[2]['id']);
    assert req(5,'evaluate',expression='input')['result']=='8'
    req(6,'disconnect');p.stdin.close();assert p.wait(timeout=10)==0
if not sys.argv[2]:
    # At the write-exit marker the CLR and managed callers should exist. Do
    # not accept a native adapter which merely acknowledges initialize.
    import signal
    signal.alarm(180)
    with subprocess.Popen(['cli/rr-dotnet','dap'],stdin=subprocess.PIPE,stdout=subprocess.PIPE) as p:
        req(1,'initialize'); req(2,'launch',trace=str(bundle/'rr'),event=str(rows[2]['event']),assembly=str(bundle/'app/RrSample.dll')); req(3,'configurationDone')
        assert req(4,'rr/position')['event']==rows[2]['event']
        threads=req(5,'threads')['threads']; assert threads
        frames=[]
        for seq,t in enumerate(threads,10): frames.extend(req(seq,'stackTrace',threadId=t['id'])['stackFrames'])
        assert any('ComputeScore' in f['name'] for f in frames),frames
        req(1000,'disconnect');p.stdin.close();assert p.wait(timeout=15)==0
    signal.alarm(0)
    subprocess.run(['rr','replay','-a',str(bundle/'rr')],check=True,timeout=180)
print('source values, event mapping (when recorded), exact seek, DAP inspection: PASS')
PY
