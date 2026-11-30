"""Build a read-only, indexed source history without holding the recording in RAM."""
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile

APPLICATION_ID = 0x52524849  # RRHI
VERSION = 1
MAX_RECORD = 8 * 1024 * 1024
HEADER = re.compile(rb"\bglobal_time:(\d+), event:`SYSCALL: write' \(state:EXITING_SYSCALL\) tid:(\d+),")
REGISTER = re.compile(rb"(?:^|\s)(rdi|rax|rdx|ebx|eax|edx):0x([\da-fA-F]+)\b")


def markers(lines):
    """rr 5.9+ annotated `rr dump`, x86-64 Linux, unbuffered syscall recording."""
    for line in lines:
        m = HEADER.search(line)
        if not m:
            continue
        regs = {k: int(v, 16) for k, v in REGISTER.findall(next(lines, b''))}
        if b'rdi' not in regs and all(k in regs for k in (b'ebx', b'eax', b'edx')):
            # An x86-64 trace may contain an unrelated compat task. In the
            # i386 write ABI ebx is the descriptor, not rdi or edi. Never
            # let that task silently satisfy a 64-bit runtime's marker.
            if regs[b'ebx'] != 198:
                continue
            raise ValueError(f'unexpected i386 write to history fd at rr event {int(m[1])}')
        if not all(k in regs for k in (b'rdi', b'rax', b'rdx')):
            raise ValueError('rr dump: missing x86-64 write registers (unsupported architecture or dump format)')
        if regs[b'rdi'] != 198:
            continue
        size = regs[b'rdx']
        if size != regs[b'rax'] or not size:
            raise ValueError(f'incomplete history write at rr event {int(m[1])}')
        yield int(m[1]), int(m[2]), size


def connect(path):
    uri = Path(path).resolve().as_uri() + '?mode=ro'
    db = sqlite3.connect(uri, uri=True)
    try:
        db.execute('PRAGMA trusted_schema=OFF')
        if (db.execute('PRAGMA application_id').fetchone()[0] != APPLICATION_ID or
                db.execute('PRAGMA user_version').fetchone()[0] != VERSION):
            raise ValueError('not a supported rr-dotnet history index')
        db.row_factory = sqlite3.Row
        return db
    except BaseException:
        db.close()
        raise


def build_index(history, destination, events=None, trace=None):
    """Publish only complete, validated indexes. events=None explicitly denotes managed-only capture."""
    destination = Path(destination).resolve()
    fd, tmp = tempfile.mkstemp(prefix='.index-', dir=destination.parent)
    os.close(fd)
    db = sqlite3.connect(tmp)
    try:
        db.executescript(f'''
          PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;
          PRAGMA application_id={APPLICATION_ID}; PRAGMA user_version={VERSION};
          CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;
          CREATE TABLE hits(id INTEGER PRIMARY KEY,event INTEGER,file TEXT NOT NULL,line INTEGER NOT NULL,
                            method TEXT NOT NULL,thread INTEGER NOT NULL,vals TEXT NOT NULL,stack INTEGER,depth INTEGER);
          CREATE TABLE stacks(id INTEGER PRIMARY KEY,callers TEXT NOT NULL UNIQUE);
          CREATE TABLE hit_keys(name TEXT NOT NULL,id INTEGER NOT NULL,PRIMARY KEY(name,id)) WITHOUT ROWID;
        ''')
        db.execute('INSERT INTO meta VALUES(?,?)', ('trace', str(trace or '')))
        @lru_cache(maxsize=512)
        def intern(callers):
            db.execute('INSERT OR IGNORE INTO stacks(callers) VALUES(?)', (callers,))
            return db.execute('SELECT id FROM stacks WHERE callers=?', (callers,)).fetchone()[0]

        count = prev = 0
        with open(history, 'rb') as f:
            for count, raw in enumerate(iter(lambda: f.readline(MAX_RECORD+1), b''), 1):
                if len(raw) > MAX_RECORD or not raw.endswith(b'\n'):
                    raise ValueError(f'truncated or oversize record {count}')
                h = json.loads(raw)
                if (not isinstance(h, dict) or not isinstance(h.get('file'), str) or not h['file']
                        or type(h.get('line')) is not int or h['line'] < 1 or not isinstance(h.get('method'), str)
                        or type(h.get('thread')) is not int or h['thread'] <= 0 or not isinstance(h.get('values'), dict)
                        or not all(isinstance(v,str) for v in h['values'].values())):
                    raise ValueError(f'invalid source history record {count}')
                ev = None
                if events is not None:
                    marker = next(events, None)
                    if marker is None:
                        raise ValueError(f'no rr write marker for record {count} (use rr record -n)')
                    ev, tid, size = marker
                    if ev <= prev or size != len(raw) or tid != h.get('osThread'):
                        raise ValueError(f'rr write marker does not match record {count} (event {ev}, tid {tid}, bytes {size}); check sidecar/trace pairing')
                    prev = ev
                stack = depth = None
                if 'callers' in h:
                    frames = h['callers']
                    if not isinstance(frames,list) or len(frames)>128 or not all(isinstance(f,dict) and isinstance(f.get('method'),str) and (f.get('file') is None or isinstance(f['file'],str)) and type(f.get('line')) is int and f['line']>=0 for f in frames):
                        raise ValueError(f'malformed caller stack in record {count}')
                    stack = intern(json.dumps(frames,separators=(',',':'),ensure_ascii=False))
                    depth = None if h.get('callersTruncated') else len(frames)
                db.execute('INSERT INTO hits VALUES(?,?,?,?,?,?,?,?,?)', (count, ev, h['file'], h['line'], h['method'], h['thread'], json.dumps(h['values'],separators=(',',':'),ensure_ascii=False),stack,depth))
                db.executemany('INSERT INTO hit_keys VALUES(?,?)', ((name,count) for name in h['values']))
        if events is not None and next(events, None) is not None:
            raise ValueError('rr contains more write markers than source records')
        if not count:
            raise ValueError('empty history: no instrumented source location ran')
        db.executescript('''
          CREATE INDEX source_hits ON hits(file,line,id);
          CREATE INDEX thread_hits ON hits(thread,id);
          ANALYZE;
        ''')
        db.commit()
        db.close()
        os.replace(tmp, destination)
        return count
    finally:
        db.close()
        Path(tmp).unlink(missing_ok=True)
