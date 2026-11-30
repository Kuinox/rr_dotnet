"""Build the unsigned VS 2022 extension with Python 3.9+ and dotnet on PATH.

Requires the SDK specified by global.json and NuGet restore access or a populated
cache. Windows runs VSCT; other systems embed the checked-in compiled menu.
"""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parent
PROJECT_DIR = ROOT / 'Timeline'
ASSEMBLY = 'RrDotNet.VisualStudio.dll'
CONTENT_TYPES = '''<?xml version="1.0" encoding="UTF-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="vsixmanifest" ContentType="text/xml" />
  <Default Extension="pkgdef" ContentType="text/plain" />
  <Default Extension="dll" ContentType="application/octet-stream" />
</Types>'''


def checked_menu(project):
    compiled = project / 'Precompiled'
    digest = hashlib.sha256((project / 'Menus.vsct').read_bytes()).hexdigest()
    recorded = (compiled / 'Menus.vsct.sha256').read_text(encoding='ascii').split()
    if not recorded or recorded[0].lower() != digest:
        raise ValueError('Stale precompiled menu: regenerate Menus.ctmenu and Menus.vsct.sha256 using VSCT.')
    menu = (compiled / 'Menus.ctmenu').read_bytes()
    if not menu:
        raise ValueError('Empty precompiled Menus.ctmenu')
    return menu


def compile_tool(directory):
    dotnet = shutil.which('dotnet')
    if not dotnet:
        raise RuntimeError('Install the .NET SDK specified in global.json and add dotnet to PATH.')
    # Timeline owns its single SDK project and the VSCT compilation target.
    subprocess.run([dotnet, 'build', 'Timeline.csproj', '-c', 'Release', '-o', str(directory)],
                   check=True, cwd=PROJECT_DIR)
    return directory / ASSEMBLY


def build(output):
    output = Path(output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        directory = Path(temp)
        menu = checked_menu(PROJECT_DIR) if os.name != 'nt' else None
        dll = compile_tool(directory)
        # The tool's command table must be compiled into the managed assembly.
        binary = dll.read_bytes()
        if (not binary.startswith(b'MZ') or b'BSJB' not in binary or b'Menus.ctmenu' not in binary
                or (menu is not None and menu not in binary)):
            raise ValueError('Missing managed timeline package or embedded Menus.ctmenu')
        staging = directory / 'extension.vsix'
        with ZipFile(staging, 'w', compression=ZIP_DEFLATED) as archive:
            archive.writestr('[Content_Types].xml', CONTENT_TYPES)
            for name in ('extension.vsixmanifest', 'Replay.pkgdef', 'Timeline.pkgdef'):
                archive.write(ROOT / name, name)
            archive.writestr(ASSEMBLY, binary)
        os.replace(staging, output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'dist' / 'rr-dotnet.vsix')
    args = parser.parse_args()
    try:
        build(args.output)
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f'VSIX build failed: {error}\n')
    print(args.output)
