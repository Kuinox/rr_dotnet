'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');
const os = require('node:os');
const { register } = require('../descriptor');
const manifest = require('../package.json');

test('manifest activates the extension and exposes the timeline', () => {
  assert.equal(manifest.main, './extension.js');
  assert.ok(manifest.contributes.commands.some(c => c.command === 'rr-dotnet.openTimeline'));
  assert.equal(manifest.contributes.debuggers[0].type, 'rr-dotnet');
  assert.equal(manifest.contributes.debuggers[0].program, undefined);
});

test('factory resolves installed adapters from a relocated extension; no repo checkout', t => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'rr with spaces '));
  t.after(() => fs.rmSync(dir, {recursive: true, force: true}));
  const context = { subscriptions: [], asAbsolutePath: name => path.join(dir, name) };
  let factory;
  register({ debug: { registerDebugAdapterDescriptorFactory(type, value) {
    assert.equal(type, 'rr-dotnet'); factory = value; return 'subscription';
  } }, DebugAdapterExecutable: class { constructor(cmd, args) { Object.assign(this, {cmd,args}); } } }, context);
  assert.deepEqual(context.subscriptions, ['subscription']);
  const resolve = configuration => factory.createDebugAdapterDescriptor({ configuration });
  assert.throws(() => resolve({}), /exactly one/);
  assert.throws(() => resolve({trace:'a',history:'b'}), /exactly one/);
  assert.throws(() => resolve({trace:'a'}), /Reinstall/);
  fs.mkdirSync(path.join(dir, 'runtime/dap'), {recursive:true});
  const dll = path.join(dir, 'runtime/dap/RrDotNet.Dap.dll');
  const pyz = path.join(dir, 'runtime/history.pyz');
  for (const name of [dll,pyz]) fs.writeFileSync(name, '');
  assert.deepEqual({...resolve({trace:'a'})}, {cmd:'dotnet',args:[dll]});
  assert.deepEqual({...resolve({history:'b'})}, {cmd:'python3',args:['-I',pyz]});
});
