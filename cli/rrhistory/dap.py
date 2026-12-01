"""Read-only DAP adapter for captured source hits, not an rr process simulator.

The cursor follows hit id order. stepIn/stepBack visit adjacent hits. With
captured stacks, next/stepOut search the hit's thread by recorded depth; with
top-only capture, next visits the adjacent hit and stepOut is unavailable.
Only the top frame has captured bindings. Boundaries leave the session stopped.
"""
import heapq
import json
import re
import sqlite3
import sys
from itertools import islice
from decimal import Decimal
from operator import eq, ne, lt, le, gt, ge
from typing import NamedTuple

from . import store

MAX_FRAME = 16 * 1024 * 1024
MAX_HEADER = 8192
PAGE_LIMIT = 500
MAX_CALLERS = 128
LANE_PIXELS = 4096
SPARSE_HITS = 8
SELECT = 'SELECT * FROM hits '


def read_message(stream):
    """Return None only on clean EOF. Never guess how to resync corrupt framing."""
    used = 0
    length = None
    while True:
        line = stream.readline(MAX_HEADER + 1 - used)
        if not line and not used:
            return None
        used += len(line)
        if used > MAX_HEADER or not line.endswith(b'\r\n'):
            raise ValueError('truncated or oversized DAP header')
        if line == b'\r\n':
            break
        name, sep, value = line[:-2].partition(b':')
        if not sep or not re.fullmatch(rb'[A-Za-z0-9-]+', name):
            raise ValueError('invalid DAP header')
        if name.lower() == b'content-length':
            value = value.strip()
            if length is not None or not re.fullmatch(rb'[0-9]{1,9}', value):
                raise ValueError('invalid or duplicate Content-Length')
            length = int(value)
    if length is None or not 0 < length <= MAX_FRAME:
        raise ValueError('missing or out-of-range Content-Length')
    data = bytearray()
    while len(data) < length:
        chunk = stream.read(length - len(data))
        if not chunk:
            raise ValueError('truncated DAP body')
        data.extend(chunk)
    message = json.loads(data.decode('utf-8'))
    if not isinstance(message, dict):
        raise ValueError('expected DAP message object')
    return message


def write_message(stream, message):
    data = json.dumps(message, separators=(',', ':'), allow_nan=False).encode('ascii')
    stream.write(f'Content-Length: {len(data)}\r\n\r\n'.encode('ascii'))
    stream.write(data)
    stream.flush()


def integer(value, field, minimum=0, maximum=2**63 - 1):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f'{field} must be an integer in [{minimum}, {maximum}]')
    return value


def text(value, field):
    if not isinstance(value, str) or not value:
        raise ValueError(f'expected nonempty {field}')
    return value


def values(row):
    result = json.loads(row['vals'])
    if not isinstance(result, dict):
        raise ValueError('captured values are not a JSON object')
    return result


def display(value):
    # The recorder captures managed values as already-formatted display strings.
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, allow_nan=False)


def render_log(template, vals):
    """Interpolate names only; bound repeated expansion of large captured values."""
    remaining, parts, end = 16384, [], 0
    for match in re.finditer(r'\{([^{}]*)\}', template):
        key = match.group(1).strip()
        value = display(vals[key]) if key in vals else '<not captured>'
        for part in (template[end:match.start()], value):
            parts.append(part[:remaining])
            if len(part) > remaining:
                return ''.join(parts) + '… [truncated]'
            remaining -= len(part)
        end = match.end()
    tail = template[end:]
    parts.append(tail[:remaining])
    return ''.join(parts) + ('… [truncated]' if len(tail) > remaining else '')


def source(path):
    return {'name': re.split(r'[/\\]', path)[-1], 'path': path}


NUMBER = r'-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]{1,4})?'
COMPARISONS = {'==': eq, '!=': ne, '<': lt, '<=': le, '>': gt, '>=': ge}


def condition(expression):
    if expression is None or expression == '':
        return None
    if isinstance(expression, str) and len(expression) <= 4096:
        m = re.fullmatch(r'([A-Za-z_][A-Za-z_0-9.]*)\s*(==|!=|<=|>=|<|>)\s*(.+)', expression.strip())
        if m:
            key, op, rhs = m.groups()
            if re.fullmatch(NUMBER, rhs):
                return key, COMPARISONS[op], Decimal(rhs)
            if rhs.startswith('"'):
                literal = json.loads(rhs)
                if isinstance(literal, str):
                    return key, COMPARISONS[op], literal
    raise ValueError('expected name op number or name op "string" (one comparison only)')


class Breakpoint(NamedTuple):
    id: int
    log: object
    predicate: object
    hit_id: object  # None = every occurrence

    def matches(self, hit_id, vals):
        if self.hit_id is not None and self.hit_id != hit_id:
            return False
        if self.predicate is None:
            return True
        key, compare, literal = self.predicate
        value = vals.get(key)
        if not isinstance(value, str):
            return False
        if isinstance(literal, Decimal):
            if len(value) > 4096 or not re.fullmatch(NUMBER, value):
                return False
            value = Decimal(value)
        return compare(value, literal)


class SourceMap:
    """Lexical directory mapping, independent of the adapter host's OS."""
    def __init__(self, mapping):
        if not isinstance(mapping, dict):
            raise ValueError('sourceFileMap must be an object of recorded-to-local path prefixes')
        self.forward, self.reverse = [], []
        for rec, local in mapping.items():
            for rules, left, right in ((self.forward, rec, local), (self.reverse, local, rec)):
                prefix = text(left, 'sourceFileMap prefix').replace('\\', '/').rstrip('/')
                target = text(right, 'sourceFileMap target')
                windows = bool(re.match(r'^(?:[A-Za-z]:/|//)', left.replace('\\', '/')))
                if any((p.lower() == prefix.lower() if windows or w else p == prefix) for p, _, w in rules):
                    raise ValueError('ambiguous sourceFileMap prefix: ' + left)
                rules.append((prefix, target, windows))
        for rules in (self.forward, self.reverse):
            rules.sort(key=lambda rule: len(rule[0]), reverse=True)

    @staticmethod
    def translate(path, rules):
        normal = path.replace('\\', '/')
        for prefix, target, windows in rules:
            part = normal[:len(prefix)]
            if (part.lower() != prefix.lower() if windows else part != prefix):
                continue
            tail = normal[len(prefix):]
            if tail and not tail.startswith('/'):
                continue
            if '..' in tail.split('/'):
                raise ValueError('parent traversal in mapped source path')
            sep = '\\' if '\\' in target else '/'
            return target.rstrip('/\\') + tail.replace('/', sep) if tail else target
        return path

    def source(self, recorded):
        return source(self.translate(recorded, self.forward))

    def recorded(self, local):
        return self.translate(local, self.reverse)


class Adapter:
    def __init__(self, send):
        self.send = send
        self.db = self.row = None
        self._callers = None
        self.paths = SourceMap({})
        self.has_key_index = False
        self.overviews = {}  # small cache for repeated stopped events in an immutable index
        self.lane_cache = None  # last (pixel width, lane), invalidated by setBreakpoints
        self.series_cache = None  # last immutable plot; seeking only changes currentId
        self.breaks = {}  # (exact recorded file, 1-based line) -> list[Breakpoint]
        self.next_bp = self.handle = 1
        self.initialized = self.configured = self.done = False
        self.line_offset = 0
        self.column = 1
        self.seq = 0

    def close(self):
        if self.db is not None:
            self.db.close()
            self.db = None

    def emit(self, **message):
        self.seq += 1
        self.send(dict(seq=self.seq, **message))

    def event(self, name, **body):
        self.emit(type='event', event=name, body=body)

    def request(self, msg):
        if msg.get('type') != 'request':
            raise ValueError('expected a DAP request')
        command = text(msg.get('command'), 'command')
        reply = dict(type='response', command=command, request_seq=integer(msg.get('seq'), 'seq'))
        # Send the response before the initialized/stopped/terminated event. Log
        # output, unlike control events, streams without accumulating in memory.
        self.post = None
        try:
            args = msg.get('arguments', {})
            if not isinstance(args, dict):
                raise ValueError('arguments must be an object')
            body = self.dispatch(command, args)
        except (ValueError, TypeError, KeyError, sqlite3.Error, OSError, RecursionError) as exc:
            self.emit(**reply, success=False, message=str(exc))
            return
        self.emit(**reply, success=True, body=body or {})
        if self.post is not None:
            self.event(self.post[0], **self.post[1])

    def stop(self, row, reason, description, **extra):
        self.handle += 1 + len(self._callers or ())  # retire frame IDs issued at previous stop
        self._callers = None
        self.row = row
        self.post = ('stopped', dict(reason=reason, description=description,
                                     threadId=row['thread'], allThreadsStopped=True, **extra))

    def dispatch(self, cmd, a):
        if cmd in ('disconnect', 'terminate'):
            self.done = True
            self.post = ('terminated', {})
            return
        if cmd == 'initialize':
            if self.initialized:
                raise ValueError('already initialized')
            if a.get('pathFormat', 'path') != 'path':
                raise ValueError('only native source paths are supported')
            self.line_offset = int(a.get('linesStartAt1', True) is False)
            self.column = int(a.get('columnsStartAt1', True) is not False)
            self.initialized = True
            return dict(supportsConfigurationDoneRequest=True, supportsStepBack=True,
                        supportsLogPoints=True, supportsConditionalBreakpoints=True,
                        supportsHitConditionalBreakpoints=True, supportsEvaluateForHovers=True,
                        supportsTerminateRequest=True, supportsDelayedStackTraceLoading=True)
        if not self.initialized:
            raise ValueError('initialize first')
        if cmd in ('launch', 'attach'):
            if self.db is not None:
                raise ValueError('history already open')
            path = text(a.get('history'), 'history path (for trace-only replay use the live adapter)')
            paths = SourceMap(a.get('sourceFileMap', {}))
            db = store.connect(path)
            try:
                db.row_factory = sqlite3.Row
                self.has_key_index = bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='hit_keys'").fetchone())
                row = db.execute(SELECT + 'ORDER BY id LIMIT 1').fetchone()
                if row is None:
                    raise ValueError('history contains no recorded hits')
            except Exception:
                db.close()
                raise
            db.create_function('rr_bp_matches', 4, self.bp_matches)
            self.db, self.row, self.paths = db, row, paths
            self.post = ('initialized', {})
            return
        if self.db is None:
            raise ValueError('launch or attach a history first')
        if cmd == 'configurationDone':
            if self.configured:
                raise ValueError('configuration already complete')
            self.configured = True
            self.stop(self.row, 'entry', 'First recorded hit')
        elif cmd == 'setExceptionBreakpoints' and not any(a.get(k) for k in ('filters','filterOptions','exceptionOptions')):
            return {'breakpoints': []}
        elif cmd == 'setBreakpoints':
            return self.breakpoints(a)
        elif cmd == 'rr/series':
            return self.series(a)
        elif cmd == 'rr/overview':
            return self.overview(a)
        elif cmd == 'rr/timeline':
            return self.timeline(a)
        elif cmd == 'rr/seek':
            row = self.db.execute(SELECT + 'WHERE id=?', (integer(a.get('id'), 'id'),)).fetchone()
            if row is None:
                raise ValueError('no such recorded hit')
            self.stop(row, 'goto', 'Selected recorded hit')
            return {'currentId': row['id']}
        elif cmd == 'threads':
            tid = self.row['thread']
            return {'threads': [dict(id=tid, name=f'Recorded thread {tid}')]}
        elif cmd == 'stackTrace':
            self.check_thread(a)
            return self.stack_trace(a)
        elif cmd == 'scopes':
            if self.frame_index(a) != 0:
                return {'scopes': []}
            return {'scopes': [dict(name='Captured locals and arguments', presentationHint='locals',
                                    variablesReference=self.handle, expensive=False)]}
        elif cmd == 'variables':
            self.check_handle(a, 'variablesReference')
            start, count = (integer(a.get(k, 0), k) for k in ('start', 'count'))
            items = () if a.get('filter') == 'indexed' else values(self.row).items()
            return {'variables': [dict(name=k, value=display(v), variablesReference=0, evaluateName=k)
                                  for k, v in islice(items, start, min(start + count, sys.maxsize) if count else None)]}
        elif cmd == 'evaluate':
            if 'frameId' in a and self.frame_index(a) != 0:
                raise ValueError('caller variables were not captured')
            key = text(a.get('expression'), 'expression').strip()
            vals = values(self.row)
            if key not in vals:
                raise ValueError('only exact captured variable names can be evaluated')
            return dict(result=display(vals[key]), variablesReference=0)
        elif cmd in ('next', 'stepOut', 'stepIn', 'stepBack', 'continue', 'reverseContinue'):
            self.check_thread(a)
            if a.get('granularity', 'statement') not in ('statement', 'line'):
                raise ValueError('history moves by recorded hits, not instructions')
            if a.get('singleThread') and not (cmd in ('next', 'stepOut') and self.depth() is not None):
                raise ValueError('this navigation command moves across all threads')
            self.move(cmd)
            return {'allThreadsContinued': True} if cmd == 'continue' else {}

        else:
            raise ValueError('unsupported history request: ' + cmd)

    def depth(self):
        if 'depth' not in self.row.keys() or self.row['depth'] is None:
            return None
        return integer(self.row['depth'], 'captured stack depth', 0, MAX_CALLERS)

    def callers(self):
        if self._callers is None:
            frames = []
            if 'stack' in self.row.keys() and self.row['stack'] is not None:
                saved = self.db.execute('SELECT callers FROM stacks WHERE id=?', (self.row['stack'],)).fetchone()
                if saved is None:
                    raise ValueError('missing captured caller stack')
                frames = json.loads(saved[0])
            depth = self.depth()
            if (not isinstance(frames, list) or len(frames) > MAX_CALLERS or
                    (depth is not None and len(frames) != depth)):
                raise ValueError('invalid captured caller stack')
            self._callers = frames
        return self._callers

    def frame_index(self, a):
        index = integer(a.get('frameId'), 'frameId') - self.handle
        if not 0 <= index <= len(self.callers()):
            raise ValueError('unknown or stale frameId')
        return index

    def stack_trace(self, a):
        start = integer(a.get('startFrame', 0), 'startFrame')
        levels = integer(a.get('levels', 0), 'levels')
        callers = self.callers()
        total = 1 + len(callers)
        end = min(total, start + levels) if levels else total
        frames = []
        for i in range(start, end):
            r = self.row if i == 0 else callers[i-1]
            frame = dict(id=self.handle+i, name=r['method'], line=0, column=0)
            if r['file']:
                frame['source'] = self.paths.source(r['file'])
                if r['line'] > 0:
                    frame.update(line=r['line']-self.line_offset, column=self.column)
            frames.append(frame)
        return dict(stackFrames=frames, totalFrames=total)

    def check_handle(self, a, name):
        if integer(a.get(name), name) != self.handle:
            raise ValueError('unknown or stale ' + name)

    def check_thread(self, a):
        if integer(a.get('threadId'), 'threadId') != self.row['thread']:
            raise ValueError('only the thread of the current hit has captured state')

    def breakpoints(self, a):
        src = a.get('source')
        local = text(src.get('path') if isinstance(src, dict) else None, 'source.path')
        path = self.paths.recorded(local)
        requested = a.get('breakpoints', [])
        if not isinstance(requested, list):
            raise ValueError('breakpoints must be an array')
        new = {k: v for k, v in self.breaks.items() if k[0] != path}
        result = []
        for bp in requested:
            if not isinstance(bp, dict):
                raise ValueError('invalid breakpoint')
            line = integer(bp.get('line'), 'line', 1-self.line_offset, 2**31-1) + self.line_offset
            log = bp.get('logMessage')
            reason = None
            hit_id = None
            try:
                predicate = condition(bp.get('condition'))
                if 'column' in bp:
                    raise ValueError('Only source-line breakpoints are supported')
                if log is not None and (not isinstance(log, str) or len(log) > 4096):
                    raise ValueError('logMessage must be text (at most 4096 characters)')
                hit = bp.get('hitCondition')
                if hit not in (None, ''):
                    if not isinstance(hit, str) or not re.fullmatch(r'[1-9][0-9]{0,18}', hit.strip()):
                        raise ValueError('hitCondition must be a positive decimal occurrence number')
                    nth = integer(int(hit.strip()), 'hitCondition', 1)
                    row = self.db.execute('SELECT id FROM hits WHERE file=? AND line=? ORDER BY id LIMIT 1 OFFSET ?',
                                          (path, line, nth-1)).fetchone()
                    if row is None:
                        raise ValueError('No such recorded occurrence at this location')
                    hit_id = row[0]
                elif not self.db.execute('SELECT 1 FROM hits WHERE file=? AND line=? LIMIT 1', (path, line)).fetchone():
                    raise ValueError('No recorded hit at this exact source path and line')
            except ValueError as e:
                reason = str(e)
            entry = dict(verified=reason is None, line=line-self.line_offset, source=source(local))
            if reason:
                entry['message'] = reason
            else:
                entry['id'] = self.next_bp
                new.setdefault((path, line), []).append(Breakpoint(self.next_bp, log, predicate, hit_id))
                self.next_bp += 1
            result.append(entry)
        if len(new) > 256:
            raise ValueError('maximum of 256 active history breakpoint locations')
        self.breaks = new
        self.overviews.clear()
        self.lane_cache = None
        return {'breakpoints': result}

    def bp_matches(self, file, line, hit_id, raw):
        group = self.breaks.get((file, line), ())
        vals = json.loads(raw) if any(bp.predicate is not None for bp in group) else None
        return any(bp.matches(hit_id, vals) for bp in group)

    def move(self, cmd):
        back = cmd in ('stepBack', 'reverseContinue')
        op, order, end_order = ('<', 'DESC', 'ASC') if back else ('>', 'ASC', 'DESC')
        current = self.row['id']
        where = f'WHERE id {op} ? '
        ordered = f'ORDER BY id {order}'
        stepping = cmd in ('stepBack', 'stepIn', 'next', 'stepOut')
        depth = self.depth()
        if cmd == 'stepOut' and depth is None:
            raise ValueError('no caller stack captured at this hit; use next or rr/seek')
        depth_step = cmd in ('next', 'stepOut') and depth is not None
        def breakpoint_rows(boundary=None):
            # Merge index scans rather than loading every intervening source hit.
            # For depth steps, stop strictly before the target: the final hit is
            # appended separately even when it is not a breakpoint location.
            bounded = 'AND id < ? ' if boundary is not None else ''
            sql = f'SELECT id FROM hits WHERE id {op} ? {bounded}AND file=? AND line=? {ordered}'
            prefix = (current, boundary) if boundary is not None else (current,)
            streams = (self.db.execute(sql, (*prefix, *key)) for key in self.breaks)
            ids = heapq.merge(*streams, key=lambda row: row['id'], reverse=back)
            for matched in ids:
                yield self.db.execute(SELECT + 'WHERE id=?', (matched['id'],)).fetchone()

        step_target = None
        if stepping:
            args = (current,)
            if depth_step:
                comparison = '<' if cmd == 'stepOut' else '<='
                where += f'AND thread=? AND depth {comparison} ? '
                args = (current, self.row['thread'], depth)
            row = self.db.execute(SELECT + where + ordered + ' LIMIT 1', args).fetchone()
            if depth_step and row is None:
                self.stop(self.row, 'pause', 'No later matching stack depth on this recorded thread')
                return
            step_target = row['id'] if row is not None else None
            candidates = [row] if row is not None else []
            if depth_step and self.breaks:
                from itertools import chain
                candidates = chain(breakpoint_rows(step_target), candidates)
        else:
            candidates = breakpoint_rows()
        for row in candidates:
            stopping_ids = []
            vals = None
            for bp in self.breaks.get((row['file'], row['line']), []):
                if vals is None and (bp.predicate is not None or bp.log is not None):
                    vals = values(row)
                if not bp.matches(row['id'], vals):
                    continue
                if bp.log is None:
                    stopping_ids.append(bp.id)
                else:
                    output = render_log(bp.log, vals)
                    self.event('output', category='console', output=output+'\n', source=self.paths.source(row['file']),
                               line=row['line']-self.line_offset)
            if stopping_ids:
                self.stop(row, 'breakpoint', 'Recorded breakpoint', hitBreakpointIds=stopping_ids)
                return
            if stepping and row['id'] == step_target:
                self.stop(row, 'step', 'Next matching stack depth' if depth_step else 'Adjacent recorded hit')
                return
        row = self.db.execute(SELECT + f'ORDER BY id {end_order} LIMIT 1').fetchone()
        self.stop(row, 'pause', 'Start of recorded history' if back else 'End of recorded history')

    def filters(self, a):
        table, cursor = 'hits', 'hits.id'
        clauses, args = [], []
        if 'variable' in a:
            if self.has_key_index:
                table = 'hit_keys JOIN hits ON hits.id=hit_keys.id'
                cursor = 'hit_keys.id'
                clauses.append('hit_keys.name=?')
            else:
                clauses.append('EXISTS (SELECT 1 FROM json_each(hits.vals) WHERE key=?)')
            args.append(text(a['variable'], 'variable'))
        for field, check in [('file', text), ('line', integer)]:
            if field in a:
                clauses.append(field + '=?')
                args.append(check(a[field], field))
        return table, cursor, clauses, args

    def location_hit_ids(self, location, group):
        """Union matches at one distinct source location, without running logpoints."""
        if any(bp.predicate is None and bp.hit_id is None for bp in group):
            # Unconditional log or stop covers all hits; only read the source index.
            for row in self.db.execute('SELECT id FROM hits WHERE file=? AND line=?', location):
                yield row[0]
        elif all(bp.hit_id is not None for bp in group):
            # Nth occurrences were resolved at binding time. Do not visit every
            # occurrence of a hot line to find one (possibly conditional) hit.
            by_id = {}
            for bp in group:
                by_id.setdefault(bp.hit_id, []).append(bp)
            for hit, bps in by_id.items():
                if any(bp.predicate is None for bp in bps):
                    yield hit
                else:
                    vals = values(self.db.execute('SELECT vals FROM hits WHERE id=?', (hit,)).fetchone())
                    if any(bp.matches(hit, vals) for bp in bps):
                        yield hit
        else:
            for row in self.db.execute('SELECT id,vals FROM hits WHERE file=? AND line=?', location):
                hit, vals = row['id'], values(row)
                if any(bp.matches(hit, vals) for bp in group):
                    yield hit

    def breakpoint_lane(self, pixels):
        if self.lane_cache is not None and self.lane_cache[0] == pixels:
            return dict(self.lane_cache[1], currentId=self.row['id'])
        first, last = self.db.execute('SELECT (SELECT min(id) FROM hits), (SELECT max(id) FROM hits)').fetchone()
        span = last - first + 1
        count = min(pixels, span)
        bins = [dict(firstId=first+i*span//count, lastId=first+(i+1)*span//count-1,
                     count=0, firstHitId=None, lastHitId=None, hitIds=[]) for i in range(count)]
        # Every hit has exactly one source location. Deduplicate within each
        # location rather than keeping a set of every matching ID in history.
        for loc, group in self.breaks.items():
            for hit in self.location_hit_ids(loc, group):
                b = bins[((hit-first+1)*count-1)//span]
                n = b['count']
                if n == 0 or hit < b['firstHitId']:
                    b['firstHitId'] = hit
                if n == 0 or hit > b['lastHitId']:
                    b['lastHitId'] = hit
                b['count'] = n + 1
                if n < SPARSE_HITS:
                    b['hitIds'].append(hit)
                elif n == SPARSE_HITS:
                    b['hitIds'].clear()  # never pass a partial list off as complete
        for b in bins:
            b['hitIds'].sort()
        result = dict(firstId=first, lastId=last, buckets=bins)
        self.lane_cache = pixels, result
        return dict(result, currentId=self.row['id'])

    def overview(self, a):
        if 'pixels' in a:
            if a.get('breakpoints') is not True:
                raise ValueError('pixels requires breakpoints:true')
            return self.breakpoint_lane(integer(a['pixels'], 'pixels', 1, LANE_PIXELS))
        count = integer(a.get('buckets', 100), 'buckets', 1, 256)
        restricted = a.get('breakpoints', False)
        if type(restricted) is not bool:
            raise ValueError('breakpoints must be a boolean')
        table, cursor, clauses, args = self.filters(a)
        key = (count, restricted, table, tuple(clauses), tuple(args))
        if key not in self.overviews:
            if restricted:
                # The join uses one row per *distinct* verified location, not per
                # configured breakpoint (log and stop may share the same line).
                if self.breaks:
                    pairs = ','.join('(?,?)' for _ in self.breaks)
                    table += f' JOIN (VALUES {pairs}) AS bp ON file=bp.column1 AND line=bp.column2'
                    args = [item for loc in self.breaks for item in loc] + args
                    if any(bp.predicate is not None or bp.hit_id is not None
                           for group in self.breaks.values() for bp in group):
                        clauses.append('rr_bp_matches(file,line,hits.id,vals)')
                else:
                    clauses.append('0')
            first = self.db.execute('SELECT min(id) FROM hits').fetchone()[0]
            last = self.db.execute('SELECT max(id) FROM hits').fetchone()[0]
            span = last - first + 1
            count = min(count, span)
            buckets = []
            clauses.append(cursor + ' BETWEEN ? AND ?')
            where = ' AND '.join(clauses)
            sql = f'SELECT count(*), min({cursor}) FROM {table} WHERE {where}'
            for i in range(count):
                lo = first + i * span // count
                hi = first + (i+1) * span // count - 1
                n, hit = self.db.execute(sql, (*args, lo, hi)).fetchone()
                buckets.append(dict(firstId=lo, lastId=hi, count=n, firstHitId=hit))
            if len(self.overviews) >= 4:
                self.overviews.pop(next(iter(self.overviews)))
            self.overviews[key] = dict(firstId=first, lastId=last, buckets=buckets)
        return dict(self.overviews[key], currentId=self.row['id'])

    def series(self, a):
        variable = text(a.get('variable'), 'variable')
        count = integer(a.get('buckets', 100), 'buckets', 1, 512)
        table, cursor, clauses, args = self.filters(a)
        if 'line' in a:
            integer(a['line'], 'line', 1)
        # Two index endpoint lookups, independent of filters or missing samples.
        start, end = self.db.execute('SELECT (SELECT min(id) FROM hits), (SELECT max(id) FROM hits)').fetchone()
        first = integer(a.get('firstId', start), 'firstId', start, end)
        last = integer(a.get('lastId', end), 'lastId', first, end)
        span = last - first + 1
        count = min(count, span)
        key = (variable, a.get('file'), a.get('line'), first, last, count)
        if self.series_cache is not None and self.series_cache[0] == key:
            return dict(self.series_cache[1], currentId=self.row['id'])

        buckets = [dict(firstId=first+i*span//count, lastId=first+(i+1)*span//count-1,
                        count=0, nonNumericCount=0, firstHitId=None, lastHitId=None,
                        firstValue=None, lastValue=None, min=None, max=None) for i in range(count)]
        clauses.append(cursor + ' BETWEEN ? AND ?')
        # No fetchall, OFFSET, sort or GROUP BY: SQLite can choose either the
        # name index or the source index and stream rows in any order. Keep only
        # the bins and the current captured JSON object, not the sample history.
        query = 'SELECT hits.id, vals FROM ' + table + ' WHERE ' + ' AND '.join(clauses)
        for row in self.db.execute(query, (*args, first, last)):
            hit = row['id']
            # Inverse of the inclusive, integer bucket boundaries above.
            b = buckets[((hit-first+1)*count-1)//span]
            raw = values(row)[variable]
            if not isinstance(raw, str) or len(raw) > 4096 or not re.fullmatch(NUMBER, raw):
                b['nonNumericCount'] += 1
                continue
            num = Decimal(raw)  # exact, no casting to SQLite REAL / binary float
            if not b['count'] or hit < b['firstHitId']:
                b['firstHitId'], b['firstValue'] = hit, raw
            if not b['count'] or hit > b['lastHitId']:
                b['lastHitId'], b['lastValue'] = hit, raw
            if not b['count'] or num < b['min']:
                b['min'] = num
            if not b['count'] or num > b['max']:
                b['max'] = num
            b['count'] += 1
        for b in buckets:
            if b['count']:
                b['min'], b['max'] = str(b['min']), str(b['max'])
        result = dict(variable=variable, firstId=first, lastId=last, buckets=buckets)
        self.series_cache = key, result
        return dict(result, currentId=self.row['id'])

    def timeline(self, a):
        table, order, clauses, args = self.filters(a)
        clauses.append(order + '>?')
        args.append(integer(a.get('after', 0), 'after'))
        limit = integer(a.get('limit', 100), 'limit', 1, PAGE_LIMIT)
        query = 'SELECT hits.id,event,file,line,method,thread,vals FROM ' + table
        where = ' WHERE ' + ' AND '.join(clauses)
        rows = self.db.execute(query + where + f' ORDER BY {order} LIMIT ?', (*args, limit+1))
        hits = []
        # Also bound a page by data size; expensive rows get smaller pages.
        size = 0
        for row in rows:
            if len(hits) == limit or (hits and size + len(row['vals']) > 1024*1024):
                return dict(hits=hits, hasMore=True, currentId=self.row['id'])
            hit = dict(row)
            size += len(hit.pop('vals'))
            hit['values'] = values(row)
            hits.append(hit)
        return dict(hits=hits, hasMore=False, currentId=self.row['id'])


def serve(inp, out):
    adapter = Adapter(lambda message: write_message(out, message))
    try:
        while not adapter.done:
            message = read_message(inp)
            if message is None:
                break
            adapter.request(message)
    finally:
        adapter.close()


def main():
    try:
        serve(sys.stdin.buffer, sys.stdout.buffer)
    except BrokenPipeError:
        return 0
    except (ValueError, RecursionError) as exc:
        print(f'rr history DAP: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
