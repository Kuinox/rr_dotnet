(() => {
  'use strict';
  const vscode = acquireVsCodeApi();
  const $ = id => document.getElementById(id);
  let events = [], matches = [], cursors = [0], selected, current;
  let ended = false, loading = true, hasMore = false, canOpenLive = false;
  const meta = e => `Hit #${e.event} · ${e.kind}${e.event === current ? ' · Current' : ''}`;
  const node = (tag, text, cls) => {
    const el = document.createElement(tag);
    el.textContent = text;
    if (cls) el.className = cls;
    return el;
  };

  function overview({ firstId, lastId, currentId, buckets }) {
    const max = buckets.reduce((n, b) => Math.max(n, b.count), 0);
    const buttons = buckets.map(({ firstId: lo, lastId: hi, firstHitId, count }) => {
      const level = count > 0 ? Math.ceil(5 * (count / max)) : 0;
      const button = node('button', '', `bin density-${level}`);
      const active = Number.isSafeInteger(currentId) && lo <= currentId && currentId <= hi;
      const canBrowse = count > 0 && Number.isSafeInteger(firstHitId) && firstHitId > 0;
      const label = `IDs ${lo}–${hi}: ${count} ${count === 1 ? 'hit' : 'hits'}${active ? ` · Current hit #${currentId}` : ''}${canBrowse ? ` · Browse from #${firstHitId}` : ''}`;
      button.title = label;
      button.setAttribute('aria-label', label);
      if (active) button.setAttribute('aria-current', 'location');
      button.disabled = !canBrowse;
      button.onclick = () => {
        if (ended || button.disabled) return;
        const after = firstHitId - 1;
        cursors = after ? [0, after] : [0];
        request({ type: 'page', after });
      };
      return button;
    });
    $('bins').replaceChildren(...buttons);
    $('overview-range').textContent = buttons.length ? `Hit IDs ${firstId}–${lastId}${max ? '' : ' · No matching hits'}` : 'No hits in this overview.';
  }

  $('breakpoints').onchange = () => {
    if (ended) return;
    $('bins').replaceChildren();
    $('overview-range').textContent = 'Updating overview…';
    vscode.postMessage({ type: 'overviewMode', breakpoints: $('breakpoints').checked });
  };

  // Keep original spellings in the samples; don't coerce empty or non-decimal strings to zero.
  const numeric = v => typeof v === 'string' && /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(v.trim()) && Number.isFinite(Number(v));
  function trend() {
    const key = $('trend-key').value;
    const samples = events.filter(e => numeric(e.values?.[key]));
    const numbers = samples.map(e => Number(e.values[key]));
    $('trend-summary').textContent = samples.length ? `${samples.length} of ${events.length} hits · First: ${samples[0].values[key]} · Last: ${samples.at(-1).values[key]} · Min ${Math.min(...numbers)} · Max ${Math.max(...numbers)}` : '';
    $('trend-samples').replaceChildren(...samples.map(e => node('li', `Hit #${e.event}: ${e.values[key]}`)));
  }
  $('trend-key').onchange = trend;
  const liveEligible = () => canOpenLive && Number.isSafeInteger(selected?.rrEvent) && selected.rrEvent > 0;
  function inspect() {
    $('detail-title').textContent = selected ? selected.label : 'No event selected';
    $('location').textContent = selected ? [`Hit #${selected.event}`, `rr event: ${selected.rrEvent ?? 'not recorded'}`, selected.location].filter(Boolean).join(' · ') : '';
    const pairs = Object.entries(selected?.values ?? {});
    $('values').replaceChildren(...pairs.map(([key, value]) => {
      const row = document.createElement('div');
      row.append(node('dt', key), node('dd', value === '' ? '""' : String(value)));
      return row;
    }));
    $('values-empty').textContent = selected ? 'No values recorded for this hit.' : 'Select a hit to inspect its values.';
    $('values-empty').hidden = pairs.length > 0;
    const keys = pairs.filter(([, v]) => numeric(v)).map(([k]) => k);
    const previousKey = $('trend-key').value;
    $('trend-key').replaceChildren(...keys.map(k => new Option(k, k)));
    $('trend-key').value = keys.includes(previousKey) ? previousKey : keys[0] ?? '';
    $('trend').hidden = !keys.length;
    trend();
    $('open-live').hidden = !liveEligible();
    $('open-live').disabled = !liveEligible() || ended || loading;
    $('seek').disabled = !selected || ended || loading;
    Array.from($('events').children).forEach((row, i) => row.firstChild.setAttribute('aria-pressed', String(matches[i] === selected)));
  }

  function render() {
    const q = $('query').value.trim().toLowerCase();
    matches = events.filter(e => (!$('kind').value || e.kind === $('kind').value) && e.search.includes(q));
    if (!matches.includes(selected)) selected = matches[0];
    $('count').textContent = loading ? 'Loading page…' : `Page ${cursors.length} · ${matches.length} of ${events.length} hits shown`;
    const rows = matches.map(item => {
      const li = document.createElement('li');
      const button = node('button', '', 'row');
      button.append(node('span', meta(item), 'meta'), node('strong', item.label));
      button.onclick = () => { selected = item; inspect(); };
      li.append(button);
      return li;
    });
    $('events').replaceChildren(...rows);
    $('prev').disabled = ended || loading || cursors.length < 2;
    $('next').disabled = ended || loading || !hasMore || !events.length;
    inspect();
  }

  function request(message) {
    events = []; hasMore = false; loading = true;
    $('error').hidden = true;
    render();
    vscode.postMessage(message);
  }
  $('query').oninput = $('kind').onchange = render;
  $('prev').onclick = () => {
    if ($('prev').disabled) return;
    cursors.pop(); request({ type: 'page', after: cursors[cursors.length - 1] });
  };
  $('next').onclick = () => {
    if ($('next').disabled) return;
    const after = events[events.length - 1].event;
    cursors.push(after); request({ type: 'page', after });
  };
  $('server-filters').onsubmit = e => {
    e.preventDefault();
    if (ended) return;
    const message = { type: 'filter' };
    for (const key of ['name', 'file']) if ($(key).value.trim()) message[key] = $(key).value.trim();
    if ($('line').value) {
      const line = Number($('line').value);
      if (!Number.isSafeInteger(line) || line < 1) return;
      message.line = line;
    }
    cursors = [0]; request(message);
  };
  $('open-live').onclick = () => {
    if (!ended && !loading && liveEligible()) vscode.postMessage({ type: 'openLive', event: selected.event });
  };
  $('seek').onclick = () => { if (!$('seek').disabled) vscode.postMessage({ type: 'seek', event: selected.event }); };

  window.addEventListener('message', ({ data }) => {
    if (ended || !data || typeof data !== 'object') return;
    if (data.type === 'ended') {
      ended = true; loading = false;
      $('ended').hidden = false; $('server-fields').disabled = true;
      $('breakpoints').disabled = true;
      for (const bin of $('bins').children) bin.disabled = true;
      render();
    } else if (data.type === 'overview' && Array.isArray(data.buckets)) {
      overview(data);
    } else if (data.type === 'error') {
      loading = false;
      $('error').textContent = String(data.message || 'Timeline request failed.');
      $('error').hidden = false;
      render();
    } else if (data.type === 'position') {
      current = data.event;
      Array.from($('events').children).forEach((li, i) => { li.firstChild.firstChild.textContent = meta(matches[i]); });
    } else if (data.type === 'timeline' && data.after === cursors[cursors.length - 1] && Array.isArray(data.events)) {
      $('error').hidden = true;
      $('title').textContent = data.title || 'Replay timeline';
      current = data.currentEvent;
      canOpenLive = data.canOpenLive === true;
      hasMore = data.hasMore === true; loading = false;
      const previous = selected?.event;
      events = data.events.filter(e => e && Number.isSafeInteger(e.event) && e.event > 0).map(e => {
        const kind = String(e.kind || 'Event'), label = String(e.label || `Hit ${e.event}`), location = String(e.location || '');
        return { ...e, kind, label, location, search: [e.event, e.rrEvent, kind, label, location, JSON.stringify(e.values)].join(' ').toLowerCase() };
      });
      selected = events.find(e => e.event === previous) || events.find(e => e.event === current);
      const kind = $('kind').value;
      const kinds = [...new Set(events.map(e => e.kind))].sort();
      $('kind').replaceChildren(new Option('All kinds', ''), ...kinds.map(k => new Option(k, k)));
      $('kind').value = kinds.includes(kind) ? kind : '';
      render();
    }
  });
  vscode.postMessage({ type: 'ready' });
})();
