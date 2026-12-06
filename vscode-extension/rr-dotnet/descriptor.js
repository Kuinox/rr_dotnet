'use strict';

const fs = require('node:fs');
const {remoteArgs} = require('./remote');

function register(vscode, context, platform = process.platform) {
  const factory = {
    createDebugAdapterDescriptor({ configuration: config }) {
      if (Boolean(config.trace) === Boolean(config.history)) {
        throw new Error('Specify exactly one of trace (rr replay) or history (indexed history).');
      }
      if (config.remote !== undefined) {
        if (!vscode.workspace.isTrusted) throw new Error('Remote replay requires a trusted workspace.');
        const location = config.history || config.trace;
        if (typeof location !== 'string' || !location.startsWith('/') || /[\x00-\x1f\x7f]/.test(location)) throw new Error('Remote history/trace must be an absolute remote POSIX path.');
        const args = remoteArgs(config.remote);
        if (config.remote.transport === 'wsl') {
          if (platform !== 'win32') throw new Error('The wsl transport requires a Windows extension host. Inside a WSL window, launch a local replay instead.');
          return new vscode.DebugAdapterExecutable('wsl.exe', args);
        }
        const runner = context.asAbsolutePath('runtime/remote.pyz');
        if (!fs.existsSync(runner)) throw new Error('Packaged remote runner is missing. Reinstall the VSIX.');
        return new vscode.DebugAdapterExecutable('python3', ['-I',runner,...args]);
      }
      const indexed = Boolean(config.history);
      const adapter = context.asAbsolutePath(indexed ? 'runtime/history.pyz' : 'runtime/dap/RrDotNet.Dap.dll');
      if (!fs.existsSync(adapter)) {
        throw new Error(`Packaged adapter not found: ${adapter}. Reinstall the VSIX, or run npm run vscode:prepublish in the extension source directory.`);
      }
      return new vscode.DebugAdapterExecutable(indexed ? 'python3' : 'dotnet', indexed ? ['-I', adapter] : [adapter]);
    }
  };
  context.subscriptions.push(vscode.debug.registerDebugAdapterDescriptorFactory('rr-dotnet', factory));
}

module.exports = { register };
