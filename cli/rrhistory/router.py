"""Select the adapter on launch; never send a build banner on the DAP wire."""
from pathlib import Path
import subprocess
import sys
import threading
from .dap import Adapter, read_message, write_message


def live(init, launch, stream, out, seq, tool):
    if not Path(tool).is_file():
        raise ValueError('Live adapter not built. Run scripts/build.sh first.')
    with subprocess.Popen(['dotnet', str(tool)], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        try:
            write_message(proc.stdin,init)
            msg = read_message(proc.stdout)
            if not msg or not msg.get('success') or msg.get('command') != 'initialize':
                raise ValueError('live adapter failed initialize')
            seq += 1
            write_message(out,dict(type='event',seq=seq,event='capabilities',body={'capabilities':{**dict.fromkeys(('supportsLogPoints','supportsConditionalBreakpoints','supportsHitConditionalBreakpoints','supportsEvaluateForHovers','supportsDelayedStackTraceLoading'),False),**msg.get('body',{})}}))
            write_message(proc.stdin,launch)
            # Child owns subsequent responses/events, including initialized. Keep
            # the sequence monotonic across the handoff (request_seq is unchanged).
            def pump():
                nonlocal seq
                while (m := read_message(proc.stdout)) is not None:
                    seq += 1
                    write_message(out, dict(m,seq=seq))
            thread = threading.Thread(target=pump,daemon=True); thread.start()
            while (request := read_message(stream)) is not None:
                write_message(proc.stdin,request)
                if request.get('command')=='disconnect': break
            proc.stdin.close()
            thread.join(timeout=8)
        finally:
            if proc.poll() is None:
                if not proc.stdin.closed: proc.stdin.close()
                try: proc.wait(timeout=3)
                except subprocess.TimeoutExpired: proc.kill()
            proc.stdout.close()


def run(tool, stream=None, out=None):
    stream = sys.stdin.buffer if stream is None else stream
    out = sys.stdout.buffer if out is None else out
    state=Adapter(lambda m:write_message(out,m)); init=None
    try:
        while not state.done and (req := read_message(stream)) is not None:
            a=req.get('arguments',{})
            if req.get('command')=='initialize': init=req
            if (init is not None and req.get('command') in ('launch','attach') and isinstance(a,dict)
                    and not a.get('history') and ('trace' in a or 'traceDir' in a)):
                try: live(init,req,stream,out,state.seq,tool)
                except (OSError,ValueError) as exc:
                    state.emit(type='response',command=req['command'],request_seq=req['seq'],success=False,message=str(exc))
                return
            state.request(req)
    finally:
        state.close()
