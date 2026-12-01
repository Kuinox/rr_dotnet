"""Exercise the stdio protocol and history navigation against real SQLite data."""
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'cli'))
from rrhistory import dap, store


class FramingTests(unittest.TestCase):
    def test_utf8_content_length_and_fragmented_pipe(self):
        class Split(io.BytesIO):
            def read(self, n):
                return super().read(min(n, 2))
        raw = '{"command":"é💙"}'.encode()
        frame = b'X-Extension: 1\r\ncontent-length: %d\r\n\r\n%s' % (len(raw), raw)
        s = Split(frame + frame)
        for _ in range(2):
            self.assertEqual(dap.read_message(s), {'command': 'é💙'})
        self.assertIsNone(dap.read_message(s))

    def test_invalid_framing(self):
        for payload in [b'\r\n', b'Content-Length: 999999999\r\n\r\n', b'Bad: ' + b'x'*8192,
                        b'Content-Length: +2\r\n\r\n{}', b'Content-Length: 2\r\n\r\n{',
                        b'Content-Length: 2\r\nContent-Length: 2\r\n\r\n{}',
                        b'Content-Length: 2\r\n\r\n[]']:
            with self.subTest(payload=payload[:50]), self.assertRaises(ValueError):
                dap.read_message(io.BytesIO(payload))


class HistoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = str(Path(tmp.name) / 'ü ?test.db')
        raw = Path(tmp.name) / 'recorded.jsonl'
        data = [('A.cs', 1, {}, 1), ('B.cs', 3, {'n':'10'}, 2), ('A.cs', 2, {'n':'20'}, 1),
                ('B.cs', 3, {'n':'30', 'a.b':'wide: 💙'}, 2), ('A.cs', 2, {'n':'40'}, 1), ('A.cs', 3, {}, 1)]
        raw.write_text(''.join(json.dumps(dict(file=f, line=l, method='M', values=v, thread=t))+'\n' for f,l,v,t in data))
        store.build_index(raw, self.path)
        self.messages = []
        self.d = dap.Adapter(self.messages.append)
        self.addCleanup(self.d.close)
        self.seq = 0
        caps = self.req('initialize', linesStartAt1=False)
        self.assertTrue(caps['supportsStepBack'])
        self.req('launch', history=self.path)
        self.assertEqual(self.messages[-1]['event'], 'initialized')
        self.req('configurationDone')
        self.assertEqual(self.messages[-1]['body']['reason'], 'entry')

    def req(self, command, ok=True, **kw):
        self.seq += 1
        self.messages.clear()
        self.d.request(dict(type='request', command=command, seq=self.seq, arguments=kw))
        r, = (m for m in self.messages if m['type'] == 'response')
        self.assertEqual(r['request_seq'], self.seq)
        self.assertEqual(r['success'], ok, r)
        return r.get('body')

    def bps(self, path, *bps):
        return self.req('setBreakpoints', source={'path':path}, breakpoints=list(bps))['breakpoints']

    def test_forward_reverse_logpoints_and_replacement(self):
        self.assertEqual([b['verified'] for b in self.bps('B.cs', dict(line=2,logMessage='n={n}/{absent}'),
                         dict(line=15), dict(line=2,condition='false'))], [True, False, False])
        bp, = self.bps('A.cs', dict(line=1))
        self.req('continue', threadId=1)
        self.assertEqual(self.messages[0]['body']['output'], 'n=10/<not captured>\n')
        self.assertEqual(self.messages[-1]['body']['hitBreakpointIds'], [bp['id']])
        self.assertEqual(self.req('rr/timeline')['currentId'], 3)
        self.req('rr/seek', id=6)
        self.req('reverseContinue', threadId=1)
        self.assertEqual(self.req('rr/timeline')['currentId'], 5)
        self.bps('A.cs')
        self.req('reverseContinue', threadId=1)
        self.assertEqual([m['body']['output'] for m in self.messages if m.get('event')=='output'],
                         ['n=30/<not captured>\n','n=10/<not captured>\n'])
        self.assertEqual(self.messages[-1]['body']['description'], 'Start of recorded history')
        self.req('continue', threadId=1)
        self.assertEqual(self.req('rr/timeline')['currentId'], 6)
        self.req('next', threadId=1)
        self.assertEqual(self.messages[-1]['body']['description'], 'End of recorded history')

    def test_conditions_and_occurrences_are_direction_independent(self):
        valid, log, missing = self.bps('B.cs', dict(line=2, condition='n >= 2e1', hitCondition='2'),
                                       dict(line=2, condition='a.b == "wide: 💙"', logMessage='n={n}'),
                                       dict(line=2, condition='absent != "anything"'))
        self.assertTrue(all(b['verified'] for b in (valid,log,missing)))
        for cmd, start in [('continue', 1), ('reverseContinue', 6)]:
            self.req('rr/seek', id=start)
            self.req(cmd, threadId=1)
            self.assertEqual(self.messages[0]['body']['output'], 'n=30\n')
            self.assertEqual(self.messages[-1]['body']['hitBreakpointIds'], [valid['id']])
            self.assertEqual(self.req('rr/timeline')['currentId'], 4)
        self.assertEqual(self.req('rr/overview', buckets=1, breakpoints=True)['buckets'][0]['count'], 1)
        self.bps('B.cs', dict(line=2, condition='n >= 20',hitCondition='1'))
        self.assertEqual(self.req('rr/overview', buckets=1, breakpoints=True)['buckets'][0]['count'], 0)
        invalid = self.bps('A.cs', *(dict(line=1, condition=c) for c in ['n == 20+1','n = 2','f() == 2', 'n > true','n == "x" || n > 2']),
                           *(dict(line=1, hitCondition=c) for c in ['0','-1','>2','3','1.0']))
        self.assertTrue(all(not b['verified'] and b['message'] for b in invalid))

    def test_cursor_stack_and_locals(self):
        self.req('rr/seek', id=4)
        self.assertEqual(self.req('threads')['threads'][0]['id'], 2)
        frame, = self.req('stackTrace', threadId=2)['stackFrames']
        self.assertEqual(frame['source']['path'], 'B.cs')
        self.assertEqual(frame['line'], 2)  # DAP client requested zero-based lines
        self.assertFalse(self.req('stackTrace', threadId=2, startFrame=1)['stackFrames'])
        scope, = self.req('scopes', frameId=frame['id'])['scopes']
        ref = scope['variablesReference']
        v = self.req('variables', variablesReference=ref)['variables']
        self.assertEqual({i['name']: i['value'] for i in v}, {'n':'30', 'a.b':'wide: 💙'})
        self.assertEqual(self.req('evaluate', expression='a.b', frameId=frame['id'])['result'], 'wide: 💙')
        self.req('evaluate', False, expression='n+1')
        self.req('rr/seek', False, id=999)
        self.req('stepOut', False, threadId=2)
        self.req('stepBack', threadId=2)
        self.req('variables', False, variablesReference=ref)
        self.req('scopes', False, frameId=frame['id'])
        self.req('stackTrace', False, threadId=2)
        self.req('next', threadId=1)
        self.assertEqual(self.req('rr/timeline')['currentId'], 4)

    def test_source_mapping_and_recorded_timeline_filters(self):
        self.d.close()
        self.d = dap.Adapter(self.messages.append)
        self.addCleanup(self.d.close)
        self.req('initialize')
        raw = Path(self.path).with_suffix('.jsonl')
        def row(file):
            return json.dumps(dict(file=file, line=5, method='Entry', thread=1, values={},
                                  callers=[dict(method='Caller', file='/build/lib/M.cs', line=6)]))
        raw.write_text('\n'.join(map(row, ['/build/src/A.cs', '/build/src2/A.cs', '/build/src/A.cs']))+'\n')
        store.build_index(raw, self.path)
        self.req('launch', False, history=self.path, sourceFileMap={'/a':'X:/', '/b':'x:/'})
        self.req('launch', history=self.path, sourceFileMap={'/build':r'C:\ws', '/build/src/':r'D:\project'})
        self.req('configurationDone')
        frames = self.req('stackTrace', threadId=1)['stackFrames']
        self.assertEqual([f['source']['path'] for f in frames], [r'D:\project\A.cs', r'C:\ws\lib\M.cs'])
        bp, = self.bps('d:/Project/A.cs', dict(line=5,logMessage='note'))
        self.assertTrue(bp['verified'])
        self.assertEqual(self.req('rr/timeline', file='/build/src/A.cs')['hits'][0]['file'], '/build/src/A.cs')
        self.assertFalse(self.req('rr/timeline', file=r'D:\project\A.cs')['hits'])
        self.assertEqual(self.req('rr/overview', file='/build/src/A.cs', breakpoints=True, buckets=1)['buckets'][0]['count'], 2)
        self.req('next', threadId=1)
        self.assertEqual(self.req('stackTrace', threadId=1)['stackFrames'][0]['source']['path'], r'C:\ws\src2\A.cs')
        self.req('continue', threadId=1)
        self.assertEqual(self.messages[0]['body']['source']['path'], r'D:\project\A.cs')
        self.bps(r'D:\project\A.cs')
        self.assertEqual(self.req('rr/overview', breakpoints=True, buckets=1)['buckets'][0]['count'], 0)

    def test_real_caller_frames_and_same_thread_depth_navigation(self):
        self.d.close()
        raw = Path(self.path).with_suffix('.jsonl')
        outer = dict(method='Outer', file=None, line=0)
        mid = dict(method='Middle', file='Frame.cs', line=9)
        rows = [(1,[outer]), (2,[]), (1,[mid,outer]), (1,None), (1,[outer]), (1,[]), (2,[])]
        def record(t, frames):
            r = dict(file='Frame.cs', line=2, method='Leaf', thread=t, values={'v':'42'})
            if frames is not None:
                r['callers'] = frames
            return r
        with raw.open('w') as f:
            for t, frames in rows:
                print(json.dumps(record(t, frames)), file=f)
            print(json.dumps(dict(record(2, [outer]), callersTruncated=True)), file=f)
        store.build_index(raw, self.path)
        self.d = dap.Adapter(self.messages.append)
        self.addCleanup(self.d.close)
        self.req('initialize', linesStartAt1=False)
        self.req('launch', history=self.path)
        self.req('configurationDone')
        self.req('next', threadId=1)
        self.assertEqual(self.req('rr/timeline')['currentId'], 5)
        # Even a step which jumps over deeper frames/other threads must emit
        # intervening logpoints and stop on an ordinary breakpoint.
        self.req('rr/seek', id=1)
        self.bps('Frame.cs', dict(line=1, hitCondition='2', logMessage='inside {v}'),
                 dict(line=1, hitCondition='3'))
        self.req('next', threadId=1)
        self.assertEqual(self.messages[0]['body']['output'], 'inside 42\n')
        self.assertEqual(self.messages[-1]['body']['reason'], 'breakpoint')
        self.assertEqual(self.req('rr/timeline')['currentId'], 3)
        self.bps('Frame.cs')
        self.req('rr/seek', id=3)
        body = self.req('stackTrace', threadId=1, startFrame=1, levels=1)
        self.assertEqual(body['totalFrames'], 3)
        frame, = body['stackFrames']
        self.assertEqual((frame['name'], frame['source']['path'], frame['line']), ('Middle','Frame.cs',8))
        caller, = self.req('stackTrace', threadId=1, startFrame=2)['stackFrames']
        self.assertNotIn('source', caller)
        self.assertEqual(caller['name'], 'Outer')
        self.assertFalse(self.req('scopes', frameId=caller['id'])['scopes'])
        self.req('evaluate', False, frameId=frame['id'], expression='v')
        self.req('stepOut', threadId=1)
        self.assertEqual(self.req('rr/timeline')['currentId'], 5)
        self.req('scopes', False, frameId=caller['id'])
        self.req('stepOut', threadId=1)
        self.assertEqual(self.req('rr/timeline')['currentId'], 6)
        self.req('stepOut', threadId=1)
        self.assertEqual(self.req('rr/timeline')['currentId'], 6)
        self.req('rr/seek', id=8)
        self.assertEqual(self.req('stackTrace', threadId=2)['totalFrames'], 2)
        self.req('stepOut', False, threadId=2)

    def test_timeline_is_filtered_paginated_and_cursor_independent(self):
        first = self.req('rr/timeline', file='A.cs', line=2, variable='n', limit=1)
        self.assertTrue(first['hasMore'])
        self.assertEqual(first['hits'], [dict(id=3,file='A.cs',line=2,event=None,method='M',thread=1,values={'n':'20'})])
        last = self.req('rr/timeline', file='A.cs', line=2, variable='n', after=3, limit=1)
        self.assertFalse(last['hasMore'])
        self.assertEqual(last['hits'][0]['id'], 5)
        self.assertEqual(last['currentId'], 1)
        self.assertEqual(self.req('rr/timeline', variable='a.b')['hits'][0]['id'], 4)
        self.assertEqual(self.req('rr/timeline', variable="' OR 1=1 --")['hits'], [])
        for a in ({'limit':0}, {'limit':dap.PAGE_LIMIT+1}, {'after':True}, {'file':None}):
            self.req('rr/timeline', False, **a)

    def test_overview_uses_global_axis_and_distinct_breakpoint_locations(self):
        # Empty breakpoint selection must not mean "all hits".
        overview = lambda **kw: self.req('rr/overview', buckets=3, **kw)
        self.assertEqual([b['count'] for b in overview(breakpoints=True)['buckets']], [0,0,0])
        self.bps('B.cs', dict(line=2), dict(line=2, logMessage='log'))
        self.bps('A.cs', dict(line=1))
        all_bp = overview(breakpoints=True)
        self.assertEqual((all_bp['firstId'], all_bp['lastId'], all_bp['currentId']), (1,6,1))
        self.assertEqual([(b['firstId'], b['lastId'], b['count'], b['firstHitId']) for b in all_bp['buckets']],
                         [(1,2,1,2), (3,4,2,3), (5,6,1,5)])
        filtered = overview(variable='a.b', file='B.cs', line=3, breakpoints=True)
        self.assertEqual([b['firstHitId'] for b in filtered['buckets']], [None,4,None])
        self.req('rr/seek', id=3)
        self.assertEqual(overview(breakpoints=True)['currentId'], 3)
        self.bps('A.cs')
        self.assertEqual([b['count'] for b in overview(breakpoints=True)['buckets']], [1,1,0])
        self.assertEqual([b['count'] for b in overview()['buckets']], [2,2,2])
        self.assertEqual(len(self.req('rr/overview')['buckets']), 6)
        self.req('rr/overview', False, buckets=257)
        self.req('rr/overview', False, breakpoints=1)

    def test_pixel_breakpoint_lane_is_global_exact_and_replaced(self):
        def lane(**kw):
            return self.req('rr/overview', breakpoints=True, pixels=2, **kw)
        self.assertEqual([b['count'] for b in lane()['buckets']], [0,0])
        self.bps('A.cs', dict(line=1,condition='n >= 40'), dict(line=1,hitCondition='2'),
                 dict(line=0,logMessage='recorded'))
        self.bps('B.cs', dict(line=2,hitCondition='2',condition='n < 99'),
                 dict(line=2,hitCondition='2',logMessage='duplicate'))
        result = lane(after=6,limit=1,file='absent',line=42,variable='absent')
        self.assertEqual([(b['count'], b['hitIds'], b['firstHitId'], b['lastHitId']) for b in result['buckets']],
                         [(1,[1],1,1), (2,[4,5],4,5)])
        self.req('rr/seek', id=2)
        queries = []
        self.d.db.set_trace_callback(queries.append)
        self.assertEqual(lane()['currentId'], 2)
        self.assertEqual(queries, [])  # cursor and page changes reuse the full lane
        self.d.db.set_trace_callback(None)
        # Replacement in A.cs removes both old locations, without clearing B.cs.
        self.bps('A.cs', dict(line=1,hitCondition='1',condition='n == 20'),
                 dict(line=1,hitCondition='2',condition='n < 0'))
        self.assertEqual([b['hitIds'] for b in lane()['buckets']], [[3],[4]])
        self.bps('B.cs')
        self.assertEqual([b['hitIds'] for b in lane()['buckets']], [[3],[]])
        self.bps('A.cs')
        self.assertTrue(all(not b['count'] for b in lane()['buckets']))
        for args in ({'pixels':2}, {'pixels':4097,'breakpoints':True}, {'pixels':True,'breakpoints':True}):
            self.req('rr/overview', False, **args)

    def test_lane_dense_counts_and_sparse_threshold(self):
        self.d.close()
        raw = Path(self.path).with_suffix('.jsonl')
        # Hits #1..9 and #11..18; setting stop+log on that line must not double count.
        with raw.open('w') as f:
            for i in range(1,19):
                print(json.dumps(dict(file='Hot.cs',line=2 if i==10 else 1,thread=1,method='M',values={})), file=f)
        store.build_index(raw, self.path)
        self.d = dap.Adapter(self.messages.append)
        self.addCleanup(self.d.close)
        self.req('initialize')
        self.req('launch', history=self.path)
        self.bps('Hot.cs', dict(line=1), dict(line=1,logMessage='x'))
        bins = self.req('rr/overview', breakpoints=True, pixels=2)['buckets']
        self.assertEqual(bins[0], dict(firstId=1,lastId=9,count=9,firstHitId=1,lastHitId=9,hitIds=[]))
        self.assertEqual(bins[1], dict(firstId=10,lastId=18,count=8,firstHitId=11,lastHitId=18,hitIds=list(range(11,19))))
        resized = self.req('rr/overview', breakpoints=True, pixels=4096)['buckets']
        self.assertEqual(len(resized),18)
        self.assertEqual([n for b in resized for n in b['hitIds']], [i for i in range(1,19) if i!=10])

    def test_series_uses_global_axis_and_recorded_source_filters(self):
        page = self.req('rr/timeline', limit=1)
        self.assertEqual(len(page['hits']), 1)
        result = self.req('rr/series', variable='n', file='A.cs', line=2, buckets=4)
        self.assertEqual((result['firstId'], result['lastId'], result['currentId']), (1, 6, 1))
        self.assertEqual([(b['firstId'], b['lastId'], b['firstValue']) for b in result['buckets']],
                         [(1, 1, None), (2, 3, '20'), (4, 4, None), (5, 6, '40')])
        self.req('rr/seek', id=4)
        self.assertEqual(self.req('rr/series', variable='n', file='A.cs', line=2, buckets=4)['currentId'], 4)
        zero, = self.req('rr/series', variable="z' OR 1=1", buckets=1)['buckets']
        self.assertEqual(zero, dict(firstId=1, lastId=6, count=0, nonNumericCount=0,
                                    firstHitId=None,lastHitId=None,min=None,max=None,firstValue=None,lastValue=None))
        self.req('rr/series', False)
        self.req('rr/series', False, variable='')
        for args in ({'buckets':513}, {'buckets':True}, {'firstId':0},
                     {'lastId':7}, {'firstId':4,'lastId':3}, {'line':0}):
            self.req('rr/series', False, variable='n', **args)

    def test_series_reads_beyond_page_and_preserves_exact_values(self):
        # Import via the real capture/index path; special values are recorded text,
        # not JSON numbers. Include an exact key that cannot be used as a JSON path.
        self.d.close()
        raw = Path(self.path).with_suffix('.jsonl')
        name = 'price[2]."net"'
        large = '9007199254740993.00000000000000000001'
        values = ['1e9999', None, 'NaN', '∞', 'not recorded', '-0.00', '2'*4097, '1e10000'] + [large]*1000
        with raw.open('w') as f:
            for v in values:
                print(json.dumps(dict(file='C.cs',line=42,method='M',thread=2,values={name:v} if v is not None else {})), file=f)
        store.build_index(raw, self.path)
        self.d = dap.Adapter(self.messages.append)
        self.addCleanup(self.d.close)
        self.req('initialize')
        self.req('launch', history=self.path)
        self.req('configurationDone')
        one, = self.req('rr/series', variable=name, buckets=1)['buckets']
        self.assertEqual(one, dict(firstId=1,lastId=1008,count=1002,nonNumericCount=5,firstHitId=1,lastHitId=1008,
                                   firstValue='1e9999',lastValue=large,min='-0.00',max='1E+9999'))
        span = self.req('rr/series', variable=name, firstId=2,lastId=4, buckets=512)
        self.assertEqual((span['firstId'], span['lastId']), (2,4))
        self.assertEqual([(b['count'], b['nonNumericCount'], b['min']) for b in span['buckets']],
                         [(0, 0, None), (0, 1, None), (0, 1, None)])
        single, = self.req('rr/series', variable=name, firstId=1008)['buckets']
        self.assertEqual((single['min'], single['max']), (large, large))

    def test_wire_session_and_recoverable_errors(self):
        inp, out = io.BytesIO(), io.BytesIO()
        for i, (cmd, args) in enumerate([('initialize', {}), ('launch', {'trace':'only'}),
                ('attach', {'history':self.path}), ('configurationDone', {}), ('disconnect', {})], 1):
            dap.write_message(inp, dict(seq=i,type='request',command=cmd,arguments=args))
        inp.seek(0)
        dap.serve(inp, out)
        out.seek(0)
        messages = list(iter(lambda: dap.read_message(out), None))
        self.assertEqual([m['seq'] for m in messages], list(range(1, len(messages)+1)))
        self.assertEqual([m['success'] for m in messages if m['type']=='response'], [True,False,True,True,True])
        self.assertEqual([m['event'] for m in messages if m['type']=='event'], ['initialized','stopped','terminated'])


if __name__ == '__main__':
    unittest.main()
