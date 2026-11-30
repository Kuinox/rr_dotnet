'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const {register} = require('../descriptor');
const {remoteArgs} = require('../remote');
const {liveLauncher} = require('../extension');

test('descriptor delegates SSH/docker/kubectl launch + attach to standalone remote.pyz without a shell', () => {
  let factory;
  const vscode = {workspace:{isTrusted:true},debug:{registerDebugAdapterDescriptorFactory(_,f){factory=f;}},DebugAdapterExecutable:class { constructor(command,args){Object.assign(this,{command,args});} }};
  register(vscode,{subscriptions:[],asAbsolutePath:p => { assert.equal(p,'runtime/remote.pyz'); return __filename; }});
  for (const [request,location] of [['launch',{history:'/never mounted here/history.sqlite'}],['attach',{trace:'/never mounted here/rr'}]]) {
    for (const transport of ['ssh','docker','kubectl']) {
      const remote = {transport,target:'my-target',cli:'/opt/tools with spaces/rr-dotnet',workDir:'/scratch dir'};
      if (transport === 'kubectl') Object.assign(remote,{container:'worker',namespace:'lab'});
      const {command,args} = factory.createDebugAdapterDescriptor({configuration:{request,...location,remote}});
      assert.equal(command,'python3');
      assert.deepEqual(args,['-I',__filename,'--transport',transport,'--target','my-target','--cli',remote.cli,'--work-dir',remote.workDir,...(transport==='kubectl'?['--container','worker','--namespace','lab']:[])]);
    }
  }
  const configuration = {history:'relative',remote:{transport:'ssh',target:'lab'}};
  assert.throws(()=>factory.createDebugAdapterDescriptor({configuration}),/absolute remote POSIX/);
  vscode.workspace.isTrusted=false;
  assert.throws(()=>factory.createDebugAdapterDescriptor({configuration}),/trusted workspace/);
});
test('refuses switch-like names, unknown fields and transport mismatches', () => {
  const cfg = {transport:'ssh',target:'rr-lab'};
  for (const change of [{target:'-oFoo'}, {target:'host\n'}, {target:'host;exit'}, {transport:'cmd'}, {shell:'sh'}, {cli:'~/bin'}, {workDir:'/scratch\n'}, {container:'worker'}, {namespace:'lab'}]) assert.throws(()=>remoteArgs({...cfg,...change}));
});
test('remote live handoff preserves transport and remote POSIX path without consulting local disk', async () => {
  let next;
  const remote = {transport:'kubectl',target:'rr-pod',namespace:'myteam',container:'rr',workDir:'/remote/scratch'};
  const open = liveLauncher({startDebugging:async (_,config)=>{next=config;return true;}},{configuration:{history:'/remote only/recording/history.sqlite',remote}},'win32');
  await open(123);
  assert.deepEqual(next.remote,remote); assert.notEqual(next.remote,remote); assert.equal(next.trace,'/remote only/recording/rr'); assert.equal(next.event,'123'); assert.equal(next.history,undefined);
});
