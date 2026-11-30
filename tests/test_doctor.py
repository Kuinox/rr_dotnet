import json
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'cli'))
from rrhistory import doctor


class HostChecks(unittest.TestCase):
    def test_reporting_does_not_run_probe(self):
        with tempfile.TemporaryDirectory() as root:
            proc=subprocess.run([sys.executable,str(ROOT/'cli/rr-dotnet'),'doctor'],env={**os.environ,'PATH':root},capture_output=True,text=True,check=True)
            report=json.loads(proc.stdout)
            self.assertNotIn('rrProbe',report)
            self.assertIsNone(report['tools']['rr'])

    @patch('rrhistory.doctor.platform.system',return_value='Linux')
    @patch('rrhistory.doctor.platform.machine',return_value='x86_64')
    def test_missing_rr_is_not_success(self,*_):
        with patch('rrhistory.doctor.shutil.which',return_value=None):
            self.assertEqual(doctor.probe()['stage'],'preflight')
            self.assertFalse(doctor.probe()['ok'])

    @patch('rrhistory.doctor.platform.system',return_value='Linux')
    @patch('rrhistory.doctor.platform.machine',return_value='x86_64')
    @patch('rrhistory.doctor.shutil.which',return_value='/rr')
    def test_record_success_is_not_replay_success(self,*_):
        with patch('rrhistory.doctor.subprocess.run',side_effect=[subprocess.CompletedProcess([],0,''),subprocess.CompletedProcess([],1,'PMU failed')]) as run:
            result=doctor.probe();self.assertFalse(result['ok']);self.assertEqual(result['stage'],'replay')
            self.assertEqual(result['diagnostic'],'PMU failed')
            folder=run.call_args_list[0].kwargs['cwd'];self.assertFalse(Path(folder).exists())
            self.assertEqual(run.call_args_list[1].args[0][1:3],['replay','-a'])
