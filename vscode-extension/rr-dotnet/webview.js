'use strict';
const { randomBytes } = require('crypto');

function attr(value) {
  return String(value).replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

function html(webview, vscode, extensionUri) {
  const asset = name => attr(webview.asWebviewUri(vscode.Uri.joinPath(extensionUri, 'media', name)));
  const nonce = randomBytes(24).toString('base64');
  return `<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src ${attr(webview.cspSource)}; script-src 'nonce-${nonce}'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Replay timeline</title><link rel="stylesheet" href="${asset('timeline.css')}"></head>
<body><main><header><p class="eyebrow">RR-DOTNET / REPLAY</p><h1 id="title">Replay timeline</h1><p>Inspect a recorded event, then seek to it in the debugger.</p></header>
<p id="error" role="alert" hidden></p>
<p id="ended" role="status" hidden>Debug session ended. This page is available for inspection only.</p>
<section class="overview" aria-labelledby="overview-title"><div class="overview-head"><h2 id="overview-title">Hit density</h2><label class="mode"><input id="breakpoints" type="checkbox" aria-describedby="overview-help">Breakpoint locations only</label></div>
<p id="overview-help">Select a bar to browse hits without seeking. Breakpoint mode includes stops and logpoints and affects only this chart.</p>
<div id="bins" role="group" aria-label="Browse by hit range"></div><p id="overview-range" role="status">Waiting for overview…</p></section>
<form id="server-filters"><fieldset id="server-fields"><legend>Filter recording</legend><div class="filters"><label>Recorded file path<input id="file" maxlength="4096" placeholder="Source path"></label><label>Line<input id="line" type="number" min="1" max="9007199254740991" step="1"></label><label>Exact value name<input id="name" maxlength="4096" placeholder="Recorded name"></label><button type="submit">Apply filters</button></div></fieldset></form>
<div class="filters" role="search"><label>Search this page<input id="query" type="search" placeholder="Event, location or value"></label><label>Event kind<select id="kind"><option value="">All kinds</option></select></label></div>
<div class="layout"><section aria-labelledby="events-title"><h2 id="events-title">Recorded events</h2><p id="count" role="status">Waiting for timeline…</p><ol id="events"></ol><nav aria-label="Event pages"><button id="prev" disabled>Previous</button><button id="next" disabled>Next</button></nav></section>
<section id="details" aria-labelledby="detail-title"><p class="eyebrow">EVENT INSPECTOR</p><h2 id="detail-title">No event selected</h2><p id="location"></p><button id="seek" disabled>Seek to event</button> <button id="open-live" hidden disabled>Open this hit in live rr</button><h3>Trace values</h3><p id="values-empty">Select a hit to inspect its values.</p><dl id="values"></dl><div id="trend" hidden><h3>Page trend</h3><label>Numeric variable<select id="trend-key"></select></label><p id="trend-summary" role="status"></p><details><summary>Samples in hit order</summary><ol id="trend-samples"></ol></details></div></section></div></main>
<script nonce="${nonce}" src="${asset('timeline.js')}"></script></body></html>`;
}
module.exports = { html };
