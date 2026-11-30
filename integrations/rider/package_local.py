#!/usr/bin/env python3
"""Build an installable plugin ZIP against an unpacked Rider and LSP4IJ (no downloads)."""
import argparse
from pathlib import Path
import os
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile


def main():
    root = Path(__file__).resolve().parent
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--rider', required=True, type=Path, help='Rider distribution root containing lib/')
    p.add_argument('--lsp4ij', required=True, type=Path, help='unpacked lsp4ij plugin root containing lib/')
    p.add_argument('--test-cp', help='optional JUnit 4 + Hamcrest classpath to compile/run tests')
    args = p.parse_args()
    paths = [str(next_dir / 'lib' / '*') for next_dir in (args.rider, args.lsp4ij)]
    main = root / 'src/main'
    version = ET.parse(main / 'resources/META-INF/plugin.xml').findtext('version')
    out = root / f'build/distributions/rr-dotnet-rider-{version}.zip'
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as work:
        classes = Path(work) / 'classes'
        classes.mkdir()
        def compile_sources(source, cp, dest):
            subprocess.run(['javac', '--release', '21', '-cp', os.pathsep.join(cp), '-d', str(dest),
                            *sorted(map(str, source.rglob('*.java')))], check=True)
        compile_sources(main / 'java', paths, classes)
        if args.test_cp:
            test = Path(work) / 'test'
            test.mkdir()
            cp = paths + [str(classes), args.test_cp, str(test)]
            compile_sources(root / 'src/test/java', cp, test)
            subprocess.run(['java', '-cp', os.pathsep.join(cp), 'org.junit.runner.JUnitCore', 'rr.rider.ReplayTest'], check=True)
        jar = Path(work) / 'rr-dotnet-rider.jar'
        subprocess.run(['jar', '--create', '--file', str(jar), '-C', str(classes), '.', '-C', str(main / 'resources'), '.'], check=True)
        with zipfile.ZipFile(out, 'w', compression=zipfile.ZIP_DEFLATED) as z:
            z.write(jar, 'rr-dotnet-rider/lib/rr-dotnet-rider.jar')
    print(out)


if __name__ == '__main__':
    main()
