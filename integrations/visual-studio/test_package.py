import json
import os
from pathlib import Path, PureWindowsPath
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from build_vsix import ROOT, PROJECT_DIR, ASSEMBLY, build, checked_menu

ENGINES = {'indexed': '{03F3D4F5-A6C7-4697-90F1-C71170DB3CE7}',
           'live': '{E4E11AC1-4195-48A9-92BB-86074D823E43}',
           'local': '{2B1E4FFC-3AD2-484E-91DB-5BD29E59076C}'}
PROTOCOL = '{A9FCBA58-58B9-4B06-A484-7BF7E59DE877}'
ENGINE_KEY = 'AD7Metrics\\Engine\\'


def sections(text):
    result = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(';'):
            continue
        if line.startswith('[$RootKey$\\') and line.endswith(']'):
            section = result.setdefault(line[len('[$RootKey$\\'):-1], {})
        else:
            key, value = line.split('=', 1)
            section[key.strip('"')] = value.strip('"')
    return result


class RegistrationTest(unittest.TestCase):
    def check_registration(self, read):
        manifest = ET.fromstring(read('extension.vsixmanifest'))
        assets = [a.attrib['Path'] for a in manifest.findall('.//{*}Asset[@Type="Microsoft.VisualStudio.VsPackage"]')]
        self.assertCountEqual(assets, ['Replay.pkgdef', 'Timeline.pkgdef'])
        reg = sections('\n'.join(read(name).decode() for name in assets))
        self.assertCountEqual((k[len(ENGINE_KEY):] for k in reg if k.startswith(ENGINE_KEY)), ENGINES.values())
        docs = (ROOT / 'README.md').read_text(encoding='utf-8')
        for mode, guid in ENGINES.items():
            expected = rf'DebugAdapterHost.Launch /LaunchJson:"C:\replay\launch.{mode}.json" /EngineGuid:"{guid}"'
            self.assertIn(expected, docs)
            section = reg[ENGINE_KEY + guid]
            self.assertEqual(section['CLSID'], '{DAB324E9-7B35-454C-ACA8-F6BB0D5C8673}')
            self.assertEqual(section.get('CustomProtocolExtension'), None if mode == 'live' else PROTOCOL)
            if mode == 'local':
                self.assertEqual(section['Adapter'], r'C:\rr-dotnet\.venv\Scripts\python.exe')
                self.assertEqual(section['AdapterArgs'], r'C:\rr-dotnet\cli\rr-dotnet dap')
            else:
                self.assertEqual(section['Adapter'], r'C:\Windows\System32\OpenSSH\ssh.exe')
                command = ('/opt/rr-dotnet/cli/rr-dotnet dap' if mode == 'indexed' else
                           'dotnet /opt/rr-dotnet/dist/RrDotNet.Dap/RrDotNet.Dap.dll')
                self.assertEqual(section['AdapterArgs'], '-T -o BatchMode=yes -o StrictHostKeyChecking=yes '
                                 f'rr-dotnet-replay exec {command}')
        protocol = reg['CLSID\\' + PROTOCOL]
        self.assertEqual(protocol['CodeBase'], '$PackageFolder$\\' + ASSEMBLY)
        self.assertEqual(protocol['Class'], 'RrDotNet.VisualStudio.IndexedProtocolExtension')
        self.assertEqual(protocol['Assembly'], Path(ASSEMBLY).stem)
        packages = {k.split('\\')[1]: v for k, v in reg.items() if k.startswith('Packages\\')}
        owner = '{F53BEB3B-1CEE-4F7B-B6B7-07D4F1A5DCA5}'
        window = reg[r'ToolWindows\{FEA3257C-F023-40BD-A726-57956642D4CE}']
        self.assertEqual(window['@'], owner)
        self.assertEqual(packages[owner]['Assembly'], protocol['Assembly'])
        self.assertEqual(packages[owner]['CodeBase'], protocol['CodeBase'])
        self.assertEqual(packages[owner]['Class'], 'RrDotNet.VisualStudio.TimelinePackage')
        self.assertEqual(reg['Menus'][owner].replace(' ', ''), ',Menus.ctmenu,1')
        return reg

    def test_registration(self):
        self.check_registration(lambda name: (ROOT / name).read_bytes())

    def test_packaged_assets(self):
        with tempfile.TemporaryDirectory() as tmp:
            if 'RR_DOTNET_TEST_VSIX' in os.environ:
                output = Path(os.environ['RR_DOTNET_TEST_VSIX'])
            else:
                output = Path(tmp) / 'replay.vsix'
                build(output)
            with ZipFile(output) as package:
                self.assertIsNone(package.testzip())
                reg = self.check_registration(package.read)
                extensions = {el.attrib['Extension'] for el in ET.fromstring(package.read('[Content_Types].xml'))}
                for name in package.namelist():
                    if name != '[Content_Types].xml':
                        self.assertIn(name.split('.')[-1], extensions)
                binary = package.read(ASSEMBLY)
                self.assertEqual(binary[:2], b'MZ')
                self.assertIn(b'BSJB', binary)  # CLR metadata root signature
                self.assertIn(b'Menus.ctmenu', binary)
                for section in reg.values():
                    if 'CodeBase' in section:
                        self.assertIn(section['Class'].split('.')[-1].encode(), binary)
                        self.assertEqual(section['CodeBase'], '$PackageFolder$\\' + ASSEMBLY)

    def test_menu_source_matches_precompiled(self):
        self.assertTrue(checked_menu(PROJECT_DIR))
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            compiled = project / 'Precompiled'
            compiled.mkdir()
            (compiled / 'Menus.vsct.sha256').write_bytes((PROJECT_DIR / 'Precompiled/Menus.vsct.sha256').read_bytes())
            (project / 'Menus.vsct').write_text('changed')
            with self.assertRaisesRegex(ValueError, 'Stale precompiled menu'):
                checked_menu(project)

    def test_missing_compiler_output_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / 'replay.vsix'
            with patch('build_vsix.compile_tool', return_value=Path(tmp) / 'missing.dll'):
                with self.assertRaises(FileNotFoundError):
                    build(output)
            self.assertFalse(output.exists())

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
