'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { Timeline } = require('../timeline');
const { liveLauncher } = require('../extension');

const folder = { uri: { fsPath: '/work' } };
const session = { configuration:{ history:'/recording/run/history.sqlite' }, workspaceFolder:folder };
test('starts a separate live session against the sibling rr folder with the mapped rr event', async () => {
  const starts = [];
  const debug = { startDebugging: async (...args) => { starts.push(args); return true; } };
  const hits = [{ id:2, event:341 }, { id:3, event:null }, { id:4, event:2**54 }];
  const timeline = new Timeline({ ...session, customRequest: async cmd => cmd === 'rr/timeline' ? {hits} : {} }, () => {}, liveLauncher(debug, session, 'linux'));
  await timeline.receive({type:'ready'});
  for (const id of [341,3,4]) await timeline.receive({type:'openLive',event:id,rrEvent:999});
  await timeline.receive({type:'openLive',event:2,rrEvent:999,trace:'/wrong'});
  assert.deepEqual(starts, [[folder, {type:'rr-dotnet',request:'launch',name:'Live rr · event 341',trace:'/recording/run/rr',event:'341'}]]);
  timeline.end(); await timeline.receive({type:'openLive',event:2});
  assert.equal(starts.length,1);
});
test('only offers handoff on Linux with an indexed session; surfaces start failure', async () => {
  const debug = {startDebugging: async () => false};
  assert.equal(liveLauncher(debug,session,'win32'),undefined);
  assert.equal(liveLauncher(debug,{configuration:{trace:'rr'}},'linux'),undefined);
  await assert.rejects(liveLauncher(debug,session,'linux')(341), /Could not open.*event 341/);
});
