"""Standalone, bounded, offline export. Only JSON is dynamic; trace text is never HTML."""
from contextlib import closing
import json
from pathlib import Path
from .store import connect


def export(history, output, after=0, limit=5000):
    if not 1 <= limit <= 10000: raise ValueError('report limit must be 1..10000')
    with closing(connect(history)) as db:
        hits = [dict(r) for r in db.execute('SELECT * FROM hits WHERE id>? ORDER BY id LIMIT ?', (after,limit))]
        total = db.execute('SELECT count(*) FROM hits').fetchone()[0]
    for hit in hits:
        hit['values'] = json.loads(hit.pop('vals'))
    data = json.dumps(dict(total=total,hits=hits),ensure_ascii=True,separators=(',',':')).replace('<','\\u003c')
    # Never overwrite an existing report/index or accidentally export locals world-readable.
    import os
    fd = os.open(output, os.O_EXCL|os.O_WRONLY|os.O_CREAT,0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        f.write(Path(__file__).with_name('report.html').read_text(encoding='utf-8').replace('__HISTORY_JSON__',data))
