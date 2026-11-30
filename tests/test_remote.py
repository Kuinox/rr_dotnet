import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest
import io

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'cli'))
from rrhistory.remote import command
from rrhistory.dap import write_message, read_message
from rrhistory.store import build_index


class Remote(unittest.TestCase):
    def test_ssh_path_quoting(self):
        cmd=command('ssh','debug-host',"/opt/a'b c/rr-dotnet",'/volume/a b')
        self.assertEqual(shlex.split(cmd[-1]),['exec',"/opt/a'b c/rr-dotnet",'dap','--work-dir','/volume/a b'])
        self.assertIn('BatchMode=yes',cmd); self.assertIn('StrictHostKeyChecking=yes',cmd); self.assertIn('-T',cmd)

    def test_exec_argv(self):
        self.assertEqual(command('docker','replay','/rr/tool'), ['docker','exec','-i','replay','/rr/tool','dap'])
        self.assertEqual(command('kubectl','pod-1','/rr/tool','/capture',container='backend',namespace='dev'),
            ['kubectl','--namespace','dev','exec','-i','pod-1','-c','backend','--','/rr/tool','dap','--work-dir','/capture'])
        for kwargs in [dict(transport='ssh',target='-oProxyCommand=x'),dict(transport='docker',target='pod',namespace='ns'),dict(transport='kubectl',target='pod',cli='relative')]:
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError): command(**kwargs)

    @unittest.skipUnless(os.name=='posix','POSIX docker/kubectl stand-ins')
    def test_remote_exec_modeled_transports_propagate_session_and_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp); raw=d/'log'; db=d/'db'; raw.write_text(json.dumps(dict(file='App.cs',line=2,thread=1,method='M',values={'n':'2'}))+'\n'); build_index(raw,db)
            data=io.BytesIO()
            for i,(cmd,args) in enumerate([('initialize',{}),('launch',{'history':str(db)}),('configurationDone',{}),('evaluate',{'expression':'n'}),('disconnect',{})],1):
                write_message(data,{'seq':i,'type':'request','command':cmd,'arguments':args})
            for exe,skip in [('docker',3),('kubectl',4)]:
                mock=d/exe;mock.write_text(f'#!/bin/sh\nshift {skip}\nexec "$@"\n');mock.chmod(0o755)
                env={**os.environ,'PATH':str(d)+os.pathsep+os.environ['PATH']}
                proc=subprocess.run([sys.executable,str(ROOT/'cli/rr-dotnet'),'remote','--transport',exe,'--target','pod','--cli',str(ROOT/'cli/rr-dotnet')],env=env,input=data.getvalue(),capture_output=True,timeout=10,check=True)
                stream=io.BytesIO(proc.stdout); msgs=list(iter(lambda:read_message(stream),None)); ev=next(x for x in msgs if x.get('command')=='evaluate'); self.assertEqual(ev['body']['result'],'2')
