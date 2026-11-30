import json
from pathlib import Path, PureWindowsPath
import re
import tempfile
import unittest
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from build_vsix import ROOT, build


class RegistrationTest(unittest.TestCase):
    def test_packaged_engine(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / 'replay.vsix'
            build(output)
            with ZipFile(output) as package:
                self.assertIsNone(package.testzip())
                types = ET.fromstring(package.read('[Content_Types].xml'))
                extensions = {el.attrib['Extension'] for el in types}
                manifest = ET.fromstring(package.read('extension.vsixmanifest'))
                for name in package.namelist():
                    if name != '[Content_Types].xml':
                        self.assertIn(name.split('.')[-1], extensions)
                asset = manifest.find('.//{*}Asset[@Type="Microsoft.VisualStudio.VsPackage"]')
                reg = package.read(asset.attrib['Path']).decode()
                sections = re.split(r'\[\$RootKey\$\\AD7Metrics\\Engine\\(\{[0-9A-F-]{36}\})\]', reg)
                engines = dict(zip(sections[1::2], sections[2::2]))
                guids = {'indexed': '{03F3D4F5-A6C7-4697-90F1-C71170DB3CE7}',
                         'live': '{E4E11AC1-4195-48A9-92BB-86074D823E43}',
                         'local': '{2B1E4FFC-3AD2-484E-91DB-5BD29E59076C}'}
                self.assertCountEqual(sections[1::2], guids.values())
                docs = (ROOT / 'README.md').read_text(encoding='utf-8')
                for mode in ('local', 'indexed', 'live'):
                    expected = rf'DebugAdapterHost.Launch /LaunchJson:"C:\replay\launch.{mode}.json" /EngineGuid:'
                    guid = re.search(re.escape(expected) + r'"([^"\n]+)"', docs).group(1)
                    self.assertEqual(guid, guids[mode])
                    section = engines[guid]
                    self.assertIn('"CLSID"="{DAB324E9-7B35-454C-ACA8-F6BB0D5C8673}"', section)
                    if mode == 'local':
                        self.assertIn(r'"Adapter"="C:\rr-dotnet\.venv\Scripts\python.exe"', section)
                        self.assertIn(r'"AdapterArgs"="C:\rr-dotnet\cli\rr-dotnet dap"', section)
                    else:
                        self.assertIn(r'"Adapter"="C:\Windows\System32\OpenSSH\ssh.exe"', section)
                        command = ('/opt/rr-dotnet/cli/rr-dotnet dap' if mode == 'indexed' else
                                   'dotnet /opt/rr-dotnet/dist/RrDotNet.Dap/RrDotNet.Dap.dll')
                        self.assertIn('"AdapterArgs"="-T -o BatchMode=yes -o StrictHostKeyChecking=yes '
                                      f'rr-dotnet-replay exec {command}"', section)

    def test_launch_contract(self):
        local = json.loads((ROOT / 'launch.local.json').read_text())
        self.assertTrue(PureWindowsPath(local['history']).is_absolute())
        self.assertNotIn('trace', local)
        indexed = json.loads((ROOT / 'launch.indexed.json').read_text())
        self.assertTrue(indexed['history'].startswith('/'))
        for config in (indexed, local):
            self.assertEqual(config['request'], 'launch')
            self.assertNotIn('trace', config)
            self.assertNotIn('$adapter', config)
        launch = json.loads((ROOT / 'launch.live.json').read_text())
        self.assertEqual(launch['request'], 'launch')
        self.assertTrue(launch['trace'].startswith('/'))
        self.assertTrue(launch['event'].isdigit())
        self.assertNotIn('$adapter', launch)  # exercise installed registration


if __name__ == '__main__':
    unittest.main()
