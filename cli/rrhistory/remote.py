"""Run DAP over authenticated, non-PTY stdio; no listening debugger port."""
import argparse
import os
import re
import shlex
import subprocess
import sys

DEFAULT_CLI = '/opt/rr-dotnet/cli/rr-dotnet'
NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,252}\Z')


def name(value, label):
    if not isinstance(value, str) or not NAME.fullmatch(value):
        raise ValueError(f'{label} must be an alias/name beginning with a letter or digit (letters, digits, dot, underscore, hyphen)')
    return value


def remote_path(value, label):
    if not isinstance(value,str) or not value.startswith('/') or any(ord(c)<32 or ord(c)==127 for c in value):
        raise ValueError(f'{label} must be an absolute remote POSIX path without control characters')
    return value


def command(transport, target, cli=DEFAULT_CLI, work_dir=None, container=None, namespace=None):
    target=name(target,'target')
    adapter=[remote_path(cli,'cli'),'dap']
    if work_dir is not None:
        adapter+=['--work-dir',remote_path(work_dir,'workDir')]
    if transport != 'kubectl' and (container is not None or namespace is not None):
        raise ValueError('--container and --namespace apply only to kubectl; docker target is the container')
    if transport=='ssh':
        # OpenSSH concatenates remote argv into shell text. Quote it ourselves,
        # forbid options masquerading as aliases, and never auto-accept a key.
        return ['ssh','-T','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','ClearAllForwardings=yes','-o','ForwardAgent=no',target,'exec '+shlex.join(adapter)]
    if transport=='docker':
        return ['docker','exec','-i',target,*adapter]
    if transport=='kubectl':
        argv=['kubectl']
        if namespace is not None: argv+=['--namespace',name(namespace,'namespace')]
        argv+=['exec','-i',target]
        if container is not None: argv+=['-c',name(container,'container')]
        return [*argv,'--',*adapter]
    raise ValueError('transport must be ssh, docker or kubectl')


def arguments(p):
    p.add_argument('--transport',choices=('ssh','docker','kubectl'),required=True)
    p.add_argument('--target',required=True,help='SSH config alias, Docker container or Kubernetes pod name')
    p.add_argument('--cli',default=DEFAULT_CLI,help='absolute path to installed remote rr-dotnet CLI')
    p.add_argument('--work-dir',help='absolute remote writable scratch directory')
    p.add_argument('--container',help='container within pod (kubectl only)')
    p.add_argument('--namespace',help='pod namespace (kubectl only)')


def run(a):
    cmd=command(a.transport,a.target,a.cli,a.work_dir,a.container,a.namespace)
    # Inherit all three streams: binary DAP on stdin/stdout, diagnostics on
    # stderr. No Python DAP framing, no decoding, no TTY or buffering layer.
    if os.name=='posix': os.execvp(cmd[0],cmd)
    return subprocess.call(cmd)


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);arguments(p)
    try: return run(p.parse_args(argv))
    except (ValueError,OSError) as ex:
        print('rr-dotnet remote: '+str(ex),file=sys.stderr);return 1

if __name__=='__main__':sys.exit(main())
