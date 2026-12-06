'use strict';

const fields = new Set(['transport','target','cli','container','namespace','workDir']);
function remoteArgs(remote) {
  if (!remote || typeof remote !== 'object' || Array.isArray(remote) || Object.keys(remote).some(k => !fields.has(k))) {
    throw new Error('Invalid remote configuration: only transport, target, cli, container, namespace and workDir are supported.');
  }
  const {transport,target} = remote;
  if (!['ssh','docker','kubectl','wsl'].includes(transport)) throw new Error('remote.transport must be ssh, docker, kubectl or wsl.');
  const wsl = transport === 'wsl';
  const name = wsl ? /^[A-Za-z0-9](?:[A-Za-z0-9._ -]{0,251}[A-Za-z0-9._-])?$/ : /^[A-Za-z0-9][A-Za-z0-9._-]{0,252}$/;
  if (typeof target !== 'string' || !name.test(target) || /[\r\n]/.test(target)) throw new Error('Specify one remote.target host, container, pod or installed WSL distribution name (not a command or option).');
  const args = ['--transport', transport, '--target', target];
  for (const [key,flag] of [['cli','--cli'],['workDir','--work-dir'],['container','--container'],['namespace','--namespace']]) {
    if (remote[key] === undefined) continue;
    const v = remote[key];
    if (key === 'cli' || key === 'workDir') {
      if (typeof v !== 'string' || !v.startsWith('/') || /[\x00-\x1f\x7f]/.test(v)) throw new Error(`remote.${key} must be an absolute remote POSIX path.`);
    } else if (transport !== 'kubectl' || typeof v !== 'string' || !/^[A-Za-z0-9][A-Za-z0-9._-]{0,252}$/.test(v) || /[\r\n]/.test(v)) {
      throw new Error(`remote.${key} must be a kubectl name and requires the kubectl transport.`);
    }
    args.push(flag,v);
  }
  // wsl.exe receives argv directly: no shell, distro default command, Python on
  // the Windows host, or wslpath conversion of already-POSIX launch paths.
  if (wsl) return ['--distribution',target,'--exec',remote.cli ?? '/opt/rr-dotnet/cli/rr-dotnet','dap',
    ...(remote.workDir !== undefined ? ['--work-dir',remote.workDir] : [])];
  return args;
}
module.exports = { remoteArgs };
