'use strict';

const fs = require('node:fs');

function register(vscode, context) {
  const factory = {
    createDebugAdapterDescriptor({ configuration: config }) {
      if (Boolean(config.trace) === Boolean(config.history)) {
        throw new Error('Specify exactly one of trace (rr replay) or history (indexed history).');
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
