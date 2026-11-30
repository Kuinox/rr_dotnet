'use strict';

// Called by vsce before collecting files. Publish outside the source tree first
// so an interrupted build cannot mix two versions of the adapter.
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const { execFileSync } = require('node:child_process');
const extension = path.resolve(__dirname, '..');
const root = path.resolve(extension, '../..');
const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'rr-dotnet-stage-'));
const runtime = path.join(temp, 'runtime');
const run = (cmd, args) => execFileSync(cmd, args, { cwd: root, stdio: 'inherit' });

try {
  run('dotnet', ['publish', 'src/RrDotNet.Dap/RrDotNet.Dap.csproj', '-c', 'Release',
    '--no-self-contained', '-p:UseAppHost=false', '-o', path.join(runtime, 'dap')]);
  for (const name of ['RrDotNet.Dap.deps.json', 'RrDotNet.Dap.runtimeconfig.json', 'RrDotNet.Dap.dll', 'Microsoft.Diagnostics.Runtime.dll']) {
    fs.accessSync(path.join(runtime, 'dap', name));
  }
  const py = path.join(temp, 'py');
  const pkg = path.join(root, 'cli/rrhistory');
  fs.cpSync(pkg, path.join(py, 'rrhistory'), { recursive: true, filter: p => fs.statSync(p).isDirectory() ? path.basename(p) !== '__pycache__' : p.endsWith('.py') });
  fs.accessSync(path.join(py, 'rrhistory/dap.py'));
  fs.writeFileSync(path.join(py, '__main__.py'), 'from rrhistory.dap import main\nraise SystemExit(main())\n');
  run('python3', ['-m', 'zipapp', py, '-o', path.join(runtime, 'history.pyz')]);
  const out = path.join(extension, 'runtime');
  fs.rmSync(out, { recursive: true, force: true });
  fs.cpSync(runtime, out, { recursive: true });
} finally {
  fs.rmSync(temp, { recursive: true, force: true });
}
