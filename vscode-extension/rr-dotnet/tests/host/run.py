"""Run the test driver inside VS Code against an installed VSIX. No npm dependencies."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--code', default='code', help='VS Code desktop CLI (e.g. VSCode-linux-x64/bin/code)')
    parser.add_argument('--no-sandbox', action='store_true', help='Only for isolated test containers without a Chromium sandbox')
    parser.add_argument('--electron', type=Path, required=True, help='VS Code desktop executable (on Linux: VSCode-linux-x64/code)')
    parser.add_argument('--vsix', type=Path, default=Path(__file__).resolve().parents[2] / 'rr-dotnet-0.1.0.vsix')
    a = parser.parse_args()
    here = Path(__file__).resolve().parent
    with tempfile.TemporaryDirectory(prefix='rr-vscode-host-') as d:
        temp = Path(d)
        extensions, workspace = temp/'extensions', temp/'recording'
        workspace.mkdir()
        settings = temp/'profile'/'User'/'settings.json'
        settings.parent.mkdir(parents=True)
        settings.write_text(json.dumps({'update.mode':'none','extensions.autoUpdate':False,'telemetry.telemetryLevel':'off'}))
        cli = [a.code, '--user-data-dir', str(temp/'profile'), '--extensions-dir', str(extensions)]
        if a.no_sandbox:
            cli.append('--no-sandbox')
        subprocess.run([*cli, '--install-extension', str(a.vsix.resolve(strict=True)), '--force'], check=True, timeout=60)
        adapters = list(extensions.glob('kuinox.rr-dotnet-*/runtime/history.pyz'))
        if len(adapters) != 1:
            raise RuntimeError(f'Expected one installed adapter; found {adapters}')
        # Produce the fixture with the installed adapter's own schema, not a mocked DAP.
        source = workspace/'Score.cs'
        source.write_text('int n = 0;\nn++;\nn *= 2;\nSystem.Console.WriteLine(n);\n')
        rows = [dict(file=str(source), line=line, thread=1, method='Score.Main', values={'n':str(i)})
                for i, line in enumerate([1, 2, 3, 2, 4])]
        (workspace/'hits.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in rows))
        sys.path.insert(0, str(adapters[0]))
        from rrhistory.store import build_index
        build_index(workspace/'hits.jsonl', workspace/'history.sqlite')
        # This fixture must be captured by the installed command inside VS Code.
        # Keep portable PDBs and stable source lines so we can inspect a real local.
        project = workspace/'Managed App'
        project.mkdir()
        (project/'Managed.csproj').write_text('<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup>'
            '<OutputType>Exe</OutputType><TargetFramework>net10.0</TargetFramework>'
            '<DebugType>portable</DebugType></PropertyGroup></Project>')
        (project/'Program.cs').write_text('int score = 7;\nscore += 5;\nSystem.Console.WriteLine(score);\n')
        subprocess.run(['dotnet', 'build', 'Managed.csproj', '-c', 'Debug', '--nologo'], cwd=project,
                       check=True, timeout=120)
        result = temp/'result.json'
        # Mirror bin/code's desktop launch: retain the caller's CLI PATH (including
        # private SDK installs) instead of resolving a new login-shell environment.
        env = dict(os.environ, VSCODE_CLI='1', RR_TEST_EXT=str(adapters[0].parents[1]), RR_TEST_RESULT=str(result))
        for key in ('ELECTRON_RUN_AS_NODE', 'VSCODE_IPC_HOOK_CLI'):
            env.pop(key, None)
        application = [str(a.electron.resolve(strict=True)), *cli[1:]]
        host = subprocess.run([*application, '--new-window', '--disable-workspace-trust', '--disable-gpu',
                        '--skip-welcome', '--skip-release-notes', '--extensionDevelopmentPath='+str(here/'probe'),
                        '--extensionTestsPath='+str(here/'suite.js'), str(workspace)], env=env, timeout=120)
        if host.returncode:
            for log in (temp/'profile'/'logs').rglob('*Recording*.log'):
                print(log.read_text(errors='replace')[-12000:], file=sys.stderr)
            host.check_returncode()
        if not result.exists():
            raise RuntimeError('VS Code exited without completing extension-host assertions')
        print(result.read_text())


if __name__ == '__main__':
    main()
