"""Linux-only WSL argv simulation plus real fixture/index/DAP. Not a WSL2 host test."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import acceptance

ROOT = Path(__file__).resolve().parents[2]


class RunnerTests(unittest.TestCase):
    def test_exact_utf16(self):
        def listing(rows):
            return ('\ufeff  NAME              STATE      VERSION\r\n'+rows).encode('utf-16-le')
        acceptance.check_version(listing(' * My Test Distro    Stopped    2\r\n'), 'My Test Distro')
        for rows in (' * My Test Distro-old Running 2', 'My Test Distro Running 1',
                     'My Test Distro Running 2\r\nMy Test Distro Stopped 1', 'My Test Distro Running ?'):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                acceptance.check_version(listing(rows), 'My Test Distro')
        with self.assertRaises(ValueError):
            acceptance.check_version(b'My Test Distro Running 2', 'My Test Distro')

    def test_real_dap_via_modeled_wsl_argv(self):
        with tempfile.TemporaryDirectory() as tmp:
            temp = Path(tmp)
            launcher = temp / 'wsl.exe'
            demo = temp / "demo $name ' café"
            win_repo = r'C:\Project with spaces\rr'
            win_demo = r"D:\Playground\demo $name ' café"
            launcher.write_text('''#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
if args == ['--list', '--verbose']:
    sys.stdout.buffer.write('  NAME STATE VERSION\\r\\n* My Linux Stopped 2\\r\\n'.encode('utf-16-le'))
    sys.exit()
assert args[:3] in (['-d','My Linux','--exec'],['--distribution','My Linux','--exec']), args
args = args[3:]
if args[:3] == ['wslpath','-a','-u']:
    print(json.loads(os.environ['FAKE_PATHS'])[args[3]])
else:
    os.execvp(args[0],args)
''', encoding='utf8')
            launcher.chmod(0o700)
            with patch.dict('os.environ', FAKE_PATHS=json.dumps({win_repo:str(ROOT), win_demo:str(demo)})):
                for _ in range(2):
                    with contextlib.redirect_stdout(io.StringIO()):
                        acceptance.run('My Linux', win_repo, win_demo, wsl=str(launcher))
                ws = json.loads((demo/'rr-wsl.code-workspace').read_text('utf8'))
                cfg, = ws['launch']['configurations']
                self.assertEqual(cfg['remote']['target'], 'My Linux')
                self.assertEqual(cfg['history'], str(demo/'history.sqlite'))
                self.assertEqual(cfg['sourceFileMap'], {'/recorded/rr-wsl':win_demo})
                (demo/'Fixture.cs').write_text('my edited file')
                with self.assertRaisesRegex(ValueError, 'exists and is not the unchanged demo'):
                    acceptance.run('My Linux', win_repo, win_demo, wsl=str(launcher))
                self.assertEqual((demo/'Fixture.cs').read_text(), 'my edited file')


if __name__ == '__main__':
    unittest.main()
