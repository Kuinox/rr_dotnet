#!/usr/bin/env python3
"""Verify the GUI acceptance exchange on one indexed replay's captured DAP streams."""
import argparse
import json
from pathlib import Path


def frames(path):
    with path.open('rb') as stream:
        while line := stream.readline():
            headers = {}
            while line != b'\r\n':
                key, value = line.decode('ascii').split(':', 1)
                headers[key.lower()] = value.strip()
                line = stream.readline()
            yield json.loads(stream.read(int(headers['content-length'])))


def verify(client, adapter):
    requests = {m['seq']: m for m in frames(client) if m['type'] == 'request'}
    seen, selectable, selected, got_stop = set(), {}, None, False
    breakpoint_ids = set()
    stepping = False
    for message in frames(adapter):
        if message['type'] == 'event' and message['event'] == 'stopped' and selected:
            got_stop = True
        if message['type'] != 'response' or not message['success']:
            continue
        req = requests[message['request_seq']]
        cmd, args, body = req['command'], req.get('arguments', {}), message.get('body', {})
        if cmd == 'launch' and args.get('history'):
            seen.add('launch')
        if cmd == 'rr/timeline':
            if args.get('after', 0) > 0 and body['hits']:
                seen.add('page')
            if not selected and not args.get('after') and not args.get('file') and not args.get('variable') and body['hits']:
                seen.add('initial timeline')
            if all(args.get(k) for k in ('file', 'line', 'variable')) and body['hits']:
                for hit in body['hits']:
                    if (hit['file'], hit['line']) != (args['file'], args['line']) or args['variable'] not in hit['values']:
                        raise ValueError('timeline returned a nonmatching hit')
                    selectable[hit['id']] = hit
                seen.add('filters')
                if stepping and selected and args['file'] == selected['file'] and args['line'] == selected['line'] and body['currentId'] != selected['id']:
                    seen.add('step retained filters')
        if cmd == 'rr/series' and any(b['count'] and b['firstHitId'] is not None and b['min'] is not None for b in body['buckets']):
            seen.add('numeric trend')
        if cmd == 'setBreakpoints' and any(bp['verified'] for bp in body['breakpoints']):
            seen.add('breakpoint')
        if cmd == 'rr/overview' and args.get('breakpoints') is True and any(b['count'] for b in body['buckets']):
            seen.add('density')
            breakpoint_ids = {b['firstHitId'] for b in body['buckets'] if b['count']}
        if cmd == 'rr/seek' and args['id'] in selectable and body['currentId'] == args['id']:
            selected, got_stop = selectable[args['id']], False
            seen.add('seek')
            if args['id'] in breakpoint_ids:
                seen.add('real breakpoint hit')
        if selected and cmd in ('stepIn', 'next', 'stepBack'):
            stepping = True
        if cmd == 'stackTrace' and got_stop and body['stackFrames']:
            top = body['stackFrames'][0]
            if (top['source']['path'], top['line']) == (selected['file'], selected['line']):
                seen.add('seek stop and source refresh')
    missing = {'launch', 'initial timeline', 'page', 'filters', 'breakpoint', 'density', 'numeric trend', 'real breakpoint hit', 'seek', 'seek stop and source refresh', 'step retained filters'} - seen
    if missing:
        raise ValueError('missing evidence: ' + ', '.join(sorted(missing)))
    return selected


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('client', type=Path, help='raw client-to-adapter DAP stream')
    parser.add_argument('adapter', type=Path, help='raw adapter-to-client DAP stream')
    args = parser.parse_args()
    hit = verify(args.client, args.adapter)
    print(f"Verified docking session requests: pages, filters, trend, step sync and breakpoint seek to #{hit['id']} ({hit['file']}:{hit['line']}).")
