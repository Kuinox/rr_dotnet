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

function publish(name, destination, dependencies) {
  run('dotnet', ['publish', `src/${name}/${name}.csproj`, '-c', 'Release',
    '--artifacts-path', path.join(temp, 'build'), '--no-self-contained', '-p:UseAppHost=false', '-o', destination]);
  for (const file of [`${name}.deps.json`, `${name}.runtimeconfig.json`, `${name}.dll`, ...dependencies]) {
    fs.accessSync(path.join(destination, file));
  }
}

try {
  const dap = path.join(runtime, 'dap');
  publish('RrDotNet.Dap', dap, ['Microsoft.Diagnostics.Runtime.dll']);
  // The unchanged extension descriptor uses dap/, whereas the unchanged CLI's
  // doctor and live DAP router look in dist/. VSIX installers need real files.
  fs.cpSync(dap, path.join(runtime, 'dist/RrDotNet.Dap'), { recursive: true });
  publish('RrDotNet.Instrument', path.join(runtime, 'dist/RrDotNet.Instrument'),
    ['Mono.Cecil.dll', 'RrDotNet.Recorder.dll']);
  const cli = path.join(runtime, 'cli');
  fs.mkdirSync(cli);
  fs.copyFileSync(path.join(root, 'cli/rr-dotnet'), path.join(cli, 'rr-dotnet'));
  fs.chmodSync(path.join(cli, 'rr-dotnet'), 0o755);
  const py = path.join(temp, 'py');
  const pkg = path.join(root, 'cli/rrhistory');
  fs.cpSync(pkg, path.join(py, 'rrhistory'), { recursive: true, filter: p => fs.statSync(p).isDirectory() ? path.basename(p) !== '__pycache__' : p.endsWith('.py') });
  fs.cpSync(path.join(py, 'rrhistory'), path.join(cli, 'rrhistory'), { recursive: true });
  fs.copyFileSync(path.join(pkg, 'report.html'), path.join(cli, 'rrhistory/report.html'));
  fs.accessSync(path.join(py, 'rrhistory/dap.py'));
  fs.writeFileSync(path.join(py, '__main__.py'), 'from rrhistory.dap import main\nraise SystemExit(main())\n');
  run('python3', ['-m', 'zipapp', py, '-o', path.join(runtime, 'history.pyz')]);
  const remote = path.join(temp, 'remote');
  fs.mkdirSync(path.join(remote, 'rrhistory'), { recursive: true });
  for (const file of ['__init__.py', 'remote.py']) fs.copyFileSync(path.join(pkg, file), path.join(remote, 'rrhistory', file));
  fs.writeFileSync(path.join(remote, '__main__.py'), 'from rrhistory.remote import main\nraise SystemExit(main())\n');
  run('python3', ['-m', 'zipapp', remote, '-o', path.join(runtime, 'remote.pyz')]);
  const out = path.join(extension, 'runtime');
  fs.rmSync(out, { recursive: true, force: true });
  fs.cpSync(runtime, out, { recursive: true });
} finally {
  fs.rmSync(temp, { recursive: true, force: true });
}
