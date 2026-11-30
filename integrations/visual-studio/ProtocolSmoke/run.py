"""Run the standalone VS protocol smoke with the current Python interpreter."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

here = Path(__file__).resolve().parent
cli = here.parents[2] / 'cli' / 'rr-dotnet'
with tempfile.TemporaryDirectory(prefix='rr timeline ') as tmp:
    bundle = Path(tmp)
    rows = [dict(file='Demo.cs', method='Demo', thread=1, line=line, values={'n': str(n)})
            for line, n in [(10, 0), (20, 2), (20, 3)]]
    (bundle / 'hits.jsonl').write_text(''.join(json.dumps(row) + '\n' for row in rows), encoding='utf-8')
    subprocess.run([sys.executable, cli, 'index', bundle, '--managed-only'], check=True)
    subprocess.run([os.environ.get('DOTNET', 'dotnet'), 'run', '--project', here, '--',
                    sys.executable, cli, bundle / 'history.sqlite'], check=True)
