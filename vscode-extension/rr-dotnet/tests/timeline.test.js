'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { Timeline, pageSize } = require('../timeline');
const hit = { id: 7, event: 258, file: 'Demo.cs', line: 11, method: 'Score', thread: 2, values: { sum: '3' } };
function fixture(reply) {
  const calls = [], messages = [];
  const timeline = new Timeline({ name: 'demo', customRequest(cmd, args) {
    if (cmd === 'rr/overview') return { buckets: [] };
    calls.push([cmd, args]); return reply(cmd, args);
  } }, msg => { if (msg.type !== 'overview') messages.push(msg); });
  return { calls, messages, timeline, receive: msg => timeline.receive(msg) };
}

test('uses indexed hit IDs for seeks, not rr event numbers; supports byte-limited pages', async () => {
  const f = fixture(() => ({ hits: [hit], currentId: 7, hasMore: true }));
  await f.receive({type:'ready'});
  assert.deepEqual(f.calls[0], ['rr/timeline', { after:0, limit:pageSize }]);
  const m = f.messages[0];
  assert.equal(m.currentEvent,7); assert.equal(m.hasMore,true);
  assert.deepEqual(m.events[0], {event:7, rrEvent:258, kind:'Thread 2', label:'Score', location:'Demo.cs:11', values:{sum:'3'}});
  await f.receive({type:'seek',event:258});
  await f.receive({type:'seek',event:'7'});
  await f.receive({type:'rr/seek',id:7});
  assert.equal(f.calls.length,1);
  await f.receive({type:'seek',event:7});
  assert.deepEqual(f.calls[1], ['rr/seek',{id:7}]);
});

test('pages with the active exact-match filters and resets cursor on filter change', async () => {
  const f = fixture(() => ({hits:[],currentId:9,hasMore:false}));
  await f.receive({type:'ready'});
  await f.receive({type:'filter', file:' F.cs ',line:9,name:' x ',other:'unsafe'});
  await f.receive({type:'page',after:7});
  assert.deepEqual(f.calls.at(-1)[1],{ after:7, file:'F.cs', line:9, variable:'x', limit:pageSize });
  await f.receive({type:'filter',line:-2});
  assert.deepEqual(f.calls.at(-1)[1],{ after:0, limit:pageSize });
});

test('stale responses cannot replace newer pages or re-enable a terminated session', async () => {
  let resolve;
  const f = fixture(() => new Promise(r => { resolve = r; }));
  const a = f.receive({type:'ready'}), first = resolve;
  const b = f.receive({type:'page',after:20});
  resolve({hits:[], currentId:3}); await b;
  first({hits:[hit],currentId:7}); await a;
  assert.equal(f.messages.length,1); assert.equal(f.messages[0].after,20);
  const c = f.timeline.stopped(); f.timeline.end(); resolve({hits:[hit]}); await c;
  await f.receive({type:'seek',event:7});
  assert.equal(f.messages.at(-1).type,'ended'); assert.equal(f.calls.length,3);
});

test('adapter errors reach the panel; disposing suppresses further work', async () => {
  const f = fixture(() => { throw new Error('History index unavailable'); });
  await f.receive({type:'ready'});
  assert.deepEqual(f.messages,[{type:'error',message:'History index unavailable'}]);
  f.timeline.dispose(); await f.receive({type:'ready'}); await f.timeline.stopped();
  assert.equal(f.calls.length,1);
});
