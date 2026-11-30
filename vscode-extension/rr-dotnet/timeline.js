'use strict';

const pageSize = 40;
const validId = n => Number.isSafeInteger(n) && n > 0;

// One controller per panel + debug session. A seek can only address a cursor
// delivered to this panel; the webview cannot dispatch arbitrary DAP requests.
class Timeline {
  constructor(session, post, openLive) {
    this.session = session;
    this.post = post;
    this.ids = new Map(); // indexed hit ID → nullable, independently recorded rr event
    this.openLive = openLive;
    this.opening = false;
    this.version = 0;
    this.chartVersion = 0;
    this.breakpointsOnly = false;
    this.after = 0;
    this.filters = {};
    this.ready = false;
    this.ended = false;
    this.disposed = false;
    this.seeking = false;
  }
  async receive(m) {
    if (this.disposed || !m || typeof m !== 'object') return;
    if (m.type === 'ready') {
      this.ready = true;
      if (this.ended) return this.end();
      return this.refresh();
    }
    if (this.ended || !this.ready) return;
    if (m.type === 'overviewMode' && typeof m.breakpoints === 'boolean') {
      this.breakpointsOnly = m.breakpoints;
      return this.overview();
    }
    if (m.type === 'page' && (m.after === 0 || validId(m.after))) {
      this.after = m.after;
      return this.load();
    }
    if (m.type === 'filter') {
      this.after = 0;
      this.filters = {};
      for (const [field, arg] of [['file', 'file'], ['name', 'variable']]) {
        if (typeof m[field] === 'string' && m[field].trim()) this.filters[arg] = m[field].trim().slice(0, 4096);
      }
      if (validId(m.line)) this.filters.line = m.line;
      return this.refresh();
    }
    if (m.type === 'openLive' && this.openLive && !this.opening) {
      const rrEvent = this.ids.get(m.event);
      if (!validId(rrEvent)) return;
      this.opening = true;
      try { await this.openLive(rrEvent); }
      catch (err) { this.error(err); }
      finally { this.opening = false; }
    }
    if (m.type === 'seek' && !this.seeking && this.ids.has(m.event)) {
      this.seeking = true;
      try {
        await this.session.customRequest('rr/seek', { id: m.event });
        if (!this.disposed && !this.ended) this.post({ type: 'position', event: m.event });
      } catch (err) { this.error(err); }
      finally { this.seeking = false; }
    }
  }
  async load() {
    const v = ++this.version;
    this.ids.clear();
    try {
      const result = await this.session.customRequest('rr/timeline', { after: this.after, limit: pageSize, ...this.filters });
      if (v !== this.version) return;
      const hits = result.hits;
      if (!Array.isArray(hits)) throw new Error('Unexpected timeline response.');
      const events = hits.slice(0, pageSize).filter(hit => validId(hit.id)).map(hit => ({
        event: hit.id, rrEvent: hit.event, kind: `Thread ${hit.thread}`, label: hit.method,
        location: `${hit.file}:${hit.line}`, values: hit.values
      }));
      this.ids = new Map(events.map(row => [row.event, row.rrEvent]));
      this.post({ type: 'timeline', events, currentEvent: result.currentId, title: this.session.name,
        after: this.after, hasMore: result.hasMore === true, canOpenLive: Boolean(this.openLive) });
    } catch (err) { if (v === this.version) this.error(err); }
  }
  refresh() { return Promise.all([this.load(), this.overview()]); }
  async overview() {
    const v = ++this.chartVersion;
    try {
      const chart = await this.session.customRequest('rr/overview', { buckets: 64, breakpoints: this.breakpointsOnly, ...this.filters });
      if (v === this.chartVersion && !this.disposed && !this.ended && Array.isArray(chart?.buckets)) {
        this.post({ type: 'overview', firstId: chart.firstId, lastId: chart.lastId,
          currentId: chart.currentId, buckets: chart.buckets });
      }
    } catch {
      // Optional extension: adapters implementing only rr/timeline still work.
      if (v === this.chartVersion && !this.disposed && !this.ended) this.post({type: 'overviewUnavailable'});
    }
  }
  stopped() { if (this.ready && !this.ended && !this.disposed) return this.refresh(); }
  breakpointsChanged() { if (this.ready && this.breakpointsOnly && !this.ended && !this.disposed) return this.overview(); }
  error(err) {
    if (!this.disposed && !this.ended) this.post({ type: 'error', message: err instanceof Error ? err.message : String(err) });
  }
  end() {
    this.ended = true; ++this.version; this.ids.clear();
    if (this.ready && !this.disposed) this.post({ type: 'ended' });
  }
  dispose() { this.disposed = true; ++this.version; this.ids.clear(); }
}
module.exports = { Timeline, pageSize };
