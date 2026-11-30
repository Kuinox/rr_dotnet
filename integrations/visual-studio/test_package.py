import json
from pathlib import Path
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
                self.assertEqual(len(engines), 2)
                docs = (ROOT / 'README.md').read_text(encoding='utf-8')
                for mode, command in [('indexed', '/opt/rr-dotnet/cli/rr-dotnet dap'),
                                      ('live', 'dotnet /opt/rr-dotnet/dist/RrDotNet.Dap/RrDotNet.Dap.dll')]:
                    expected = rf'DebugAdapterHost.Launch /LaunchJson:"C:\replay\launch.{mode}.json" /EngineGuid:'
                    guid = re.search(re.escape(expected) + r'"([^"\n]+)"', docs).group(1)
                    section = engines[guid]
                    self.assertIn('"CLSID"="{DAB324E9-7B35-454C-ACA8-F6BB0D5C8673}"', section)
                    self.assertIn(f'StrictHostKeyChecking=yes rr-dotnet-replay exec {command}"', section)

    def test_launch_contract(self):
        launch = json.loads((ROOT / 'launch.live.json').read_text())
        self.assertEqual(launch['request'], 'launch')
        self.assertTrue(launch['trace'].startswith('/'))
        self.assertTrue(launch['event'].isdigit())
        self.assertNotIn('$adapter', launch)  # exercise installed registration


if __name__ == '__main__':
    unittest.main()
