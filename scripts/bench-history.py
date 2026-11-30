#!/usr/bin/env python3
"""Reproducible synthetic index/query benchmark, deliberately excludes rr and app capture time."""
import argparse
import json
from pathlib import Path
import statistics
import sys
import tempfile
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'cli'))
from rrhistory import store

p=argparse.ArgumentParser(description=__doc__);p.add_argument('--hits',type=int,default=100000);a=p.parse_args()
if not 1000<=a.hits<=3000000: p.error('--hits must be 1000..3000000')
with tempfile.TemporaryDirectory() as tmp:
    raw=Path(tmp)/'hits'; index=Path(tmp)/'index'
    with raw.open('wb') as out:
        for i in range(a.hits):
            out.write((json.dumps(dict(file='Loop.cs',line=i%64+1,method='Update',thread=i%3+1,values={'i':str(i)}),separators=(',',':'))+'\n').encode())
    t=time.perf_counter();store.build_index(raw,index);elapsed=time.perf_counter()-t
    print(f'{a.hits:,} hits, index {index.stat().st_size/1048576:.1f} MiB; build {elapsed:.2f}s ({a.hits/elapsed:,.0f} hits/s)')
    db=store.connect(index)
    for label,sql,args in [('seek','SELECT * FROM hits WHERE id=?',lambda i:(1+(i*7919)%a.hits,)),('100 source hits','SELECT * FROM hits WHERE file=? AND line=? AND id>? ORDER BY id LIMIT 100',lambda i:('Loop.cs',1+i%64,i*73%a.hits))]:
        times=[]
        for i in range(300):
            t=time.perf_counter_ns();list(db.execute(sql,args(i)));times.append((time.perf_counter_ns()-t)/1e6)
        print(f'{label}: median {statistics.median(times):.3f} ms, p95 {sorted(times)[284]:.3f} ms (warm local SQLite, no UI or wire)')
    db.close()
