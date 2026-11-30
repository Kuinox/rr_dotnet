'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const { html } = require('../webview');
const script = fs.readFileSync(require.resolve('../media/timeline.js'), 'utf8');

// Exercise the actual message listener and DOM handlers without Electron.
function panel() {
  class Element {
    children = []; value = ''; textContent = ''; hidden = false;
    get firstChild() { return this.children[0]; }
    append(...nodes) { this.children.push(...nodes); }
    replaceChildren(...nodes) { this.children = nodes; }
    setAttribute(key, value) { this[key] = value; }
  }
  const markup = html({ asWebviewUri: x => x, cspSource: 'test:' }, { Uri: { joinPath: (...s) => s.join('/') } }, 'extension');
  const dom = Object.fromEntries([...markup.matchAll(/id="([\w-]+)"/g)].map(([, id]) => [id, new Element()]));
  let listen;
  const sent = [];
  vm.runInNewContext(script, { document: { createElement: () => new Element(), getElementById: id => dom[id] },
    Option: Element, window: { addEventListener: (_, fn) => { listen = fn; } },
    acquireVsCodeApi: () => ({ postMessage: m => sent.push(structuredClone(m)) }) });
  const message = data => listen({ data });
  const page = (after, ids, hasMore) => message({ type: 'timeline', after, hasMore,
    events: ids.map(event => ({ event, rrEvent: null, label: `method ${event}`, values: { n: String(event) } })) });
  return { dom, message, sent, page };
}

test('next uses last unfiltered hit; previous traverses prior page cursors', () => {
  const { dom, sent, page } = panel();
  assert.deepEqual(sent, [{ type: 'ready' }]);
  page(0, [3, 7], true);
  dom.query.value = 'method 3'; dom.query.oninput();
  assert.equal(dom.events.children.length, 1);
  dom.next.onclick(); dom.next.onclick();
  assert.deepEqual(sent.slice(1), [{ type: 'page', after: 7 }]);
  page(7, [11, 13], true); dom.next.onclick(); page(13, [17], false);
  assert.ok(dom.next.disabled);
  dom.prev.onclick(); page(7, [11, 13], true); dom.prev.onclick();
  assert.deepEqual(sent.slice(-3).map(m => m.after), [13, 7, 0]);
});

const overview = { type: 'overview', firstId: 1, lastId: 30, currentId: 24, buckets: [
  { firstId: 1, lastId: 10, count: 1, firstHitId: 1 },
  { firstId: 11, lastId: 20, count: 0, firstHitId: null },
  { firstId: 21, lastId: 30, count: 7, firstHitId: 23 }
] };

test('density bins browse from first matching hit without seeking and replace cursor history', () => {
  const { dom, sent, message, page } = panel();
  page(0, [2], true); dom.next.onclick(); page(2, [4], true);
  message(overview);
  const [low, empty, high] = dom.bins.children;
  assert.match(low.className, /density-1/); assert.match(high.className, /density-5/);
  assert.equal(high['aria-current'], 'location');
  assert.match(high['aria-label'], /IDs 21–30: 7 hits/); assert.equal(high.title, high['aria-label']);
  assert.ok(empty.disabled); empty.onclick(); high.onclick();
  page(22, [23], true); dom.prev.onclick(); page(0, [1], true);
  low.onclick(); page(0, [1], true);
  assert.ok(dom.prev.disabled);
  assert.deepEqual(sent.slice(2), [22, 0, 0].map(after => ({ type: 'page', after })));
});

test('overview mode leaves inspected page untouched; ended disables chart actions', () => {
  const { dom, sent, message, page } = panel();
  page(0, [9], false); message(overview);
  for (const checked of [true, false]) {
    dom.breakpoints.checked = checked; dom.breakpoints.onchange();
    assert.deepEqual(sent.at(-1), { type: 'overviewMode', breakpoints: checked });
    message(overview);
  }
  assert.match(dom.location.textContent, /Hit #9/); assert.equal(dom.seek.disabled, false);
  message({ type: 'ended' }); assert.ok(dom.breakpoints.disabled && dom.bins.firstChild.disabled);
  dom.breakpoints.onchange(); dom.bins.firstChild.onclick(); assert.equal(sent.length, 3);
});

test('live action requires capability and positive safe rr event but sends only indexed ID', () => {
  const { dom, sent, message } = panel();
  const btn = dom['open-live'];
  const load = (canOpenLive, rrEvent, after = 0) => message({ type: 'timeline', after, hasMore: true, canOpenLive, events: [{ event: 19, rrEvent }] });
  for (const [flag, event] of [[false, 345], ['true', 345], [true, null], [true, 0], [true, -1], [true, 1.1], [true, 2 ** 53], [true, '345']]) {
    load(flag, event); assert.ok(btn.hidden && btn.disabled); btn.onclick();
  }
  load(true, 345); assert.equal(btn.hidden || btn.disabled, false); btn.onclick();
  dom.next.onclick(); assert.ok(btn.disabled); btn.onclick();
  load(true, 345, 19); message({ type: 'ended' }); assert.ok(btn.disabled); btn.onclick();
  assert.deepEqual(sent, [{ type: 'ready' }, { type: 'openLive', event: 19 }, { type: 'page', after: 19 }]);
});

test('numeric trend covers the whole page, skips nonnumeric samples and supports switching variables', () => {
  const { dom, message } = panel();
  message({ type: 'timeline', after: 0, events: [
    { event: 1, label: 'start', values: { speed: '-2', mass: '4' } },
    { event: 2, values: { speed: ' ', mass: 'none' } },
    { event: 3, values: { speed: '1e2', mass: '6' } }
  ] });
  dom.query.value = 'start'; dom.query.oninput();
  assert.equal(dom.trend.hidden, false);
  assert.match(dom['trend-summary'].textContent, /2 of 3 hits · First: -2 · Last: 1e2 · Min -2 · Max 100/);
  dom['trend-key'].value = 'mass'; dom['trend-key'].onchange();
  assert.deepEqual(dom['trend-samples'].children.map(el => el.textContent), ['Hit #1: 4', 'Hit #3: 6']);
});

test('exact filters reset paging; empty fields omitted and invalid lines rejected', () => {
  const { dom, sent, page } = panel();
  page(0, [5], true); dom.next.onclick(); page(5, [9], false);
  const submit = () => dom['server-filters'].onsubmit({ preventDefault() {} });
  dom.file.value = ' Demo.cs '; dom.name.value = 'counter'; dom.line.value = '1.5';
  submit(); assert.equal(sent.length, 2);
  dom.line.value = '23'; submit();
  assert.deepEqual(sent.at(-1), { type: 'filter', file: 'Demo.cs', line: 23, name: 'counter' });
  page(0, [12], false); assert.ok(dom.prev.disabled);
  dom.file.value = dom.line.value = dom.name.value = ''; submit();
  assert.deepEqual(sent.at(-1), { type: 'filter' });
});

test('inspect nullable rr event and seek by hit ID; ended stays read-only', () => {
  const { dom, sent, page, message } = panel();
  page(0, [3, 7], true); dom.events.children[1].firstChild.onclick();
  assert.match(dom.location.textContent, /rr event: not recorded/);
  assert.deepEqual(dom.values.firstChild.children.map(cell => cell.textContent), ['n', '7']);
  dom.seek.onclick(); assert.deepEqual(sent.at(-1), { type: 'seek', event: 7 });
  message({ type: 'error', message: 'Seek failed' }); assert.equal(dom.error.textContent, 'Seek failed'); assert.equal(dom.error.hidden, false);
  message({ type: 'ended' }); page(0, [19], true); dom.query.oninput(); dom.seek.onclick();
  assert.deepEqual(dom.values.firstChild.children.map(cell => cell.textContent), ['n', '7']);
  assert.ok(dom.seek.disabled && dom.next.disabled && dom['server-fields'].disabled);
  assert.equal(sent.length, 2);
});
