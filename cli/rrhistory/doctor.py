"""Read-only environment report; optional throwaway record/replay exercises rr itself."""
from pathlib import Path
import os
import platform
import shutil
import sqlite3
import subprocess
import tempfile


def details(root):
    checks = {}
    for tool in ('rr','gdb','dotnet'):
        exe=shutil.which(tool)
        if not exe:
            checks[tool] = None
            continue
        try:
            p=subprocess.run([exe,'--version'],capture_output=True,text=True,timeout=8)
            lines=(p.stdout+p.stderr).strip().splitlines()
            checks[tool]={'path':exe,'version':lines[0] if lines else '(no version output)','exit':p.returncode}
        except (OSError,subprocess.TimeoutExpired) as ex:
            checks[tool]={'path':exe,'error':str(ex)}
    knobs={}
    for name in ('perf_event_paranoid','yama/ptrace_scope'):
        try: knobs[name]=(Path('/proc/sys/kernel')/name).read_text().strip()
        except OSError: pass
    return dict(platform=platform.platform(),architecture=platform.machine(),sqlite=sqlite3.sqlite_version,
                tools=checks,kernel=knobs,builds={name:(Path(root)/'dist'/name/(name+'.dll')).is_file()
                                                 for name in ('RrDotNet.Instrument','RrDotNet.Dap')})


def probe():
    if platform.system()!='Linux' or platform.machine()!='x86_64':
        return {'ok':False,'stage':'preflight','diagnostic':'workbench rr capture requires Linux x86-64'}
    rr=shutil.which('rr')
    if not rr: return {'ok':False,'stage':'preflight','diagnostic':'rr executable not on PATH'}
    # Use isolated rr storage, not latest-trace or any existing user recording.
    with tempfile.TemporaryDirectory(prefix='rr-dotnet-doctor-') as tmp:
        trace=str(Path(tmp)/'tiny'); env={**os.environ,'_RR_TRACE_DIR':tmp}
        for stage,cmd in [('record',[rr,'record','-n','-o',trace,'/bin/true']),('replay',[rr,'replay','-a',trace])]:
            try:
                res=subprocess.run(cmd,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                                   text=True,errors='replace',cwd=tmp,env=env,timeout=30)
            except (OSError,subprocess.TimeoutExpired) as exc:
                return {'ok':False,'stage':stage,'diagnostic':str(exc)}
            if res.returncode:
                return {'ok':False,'stage':stage,'exit':res.returncode,'diagnostic':res.stdout[-4000:].strip()}
    return {'ok':True,'stage':'replay','diagnostic':'Successfully recorded and replayed /bin/true. This is not the managed debugger acceptance test.'}
