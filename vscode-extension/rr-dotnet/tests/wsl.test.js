'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const {register} = require('../descriptor');
const {liveLauncher} = require('../extension');

function factory(platform='win32', isTrusted=true) {
  let factory;
  register({workspace:{isTrusted}, debug:{registerDebugAdapterDescriptorFactory(_,f){factory=f;}},
    DebugAdapterExecutable:class {constructor(command,args){this.command=command;this.args=args;}}},
    {subscriptions:[],asAbsolutePath(){throw Error('WSL must not resolve local Python/adapter');}},platform);
  return configuration => factory.createDebugAdapterDescriptor({configuration});
}
const remote={transport:'wsl',target:'Ubuntu Dev'};
const config={type:'rr-dotnet',request:'launch',remote,history:'/home/dev/app/history.sqlite',sourceFileMap:{'/home/dev/src':'C:\\src tree'}};

test('Windows WSL launch and attach run fixed wsl.exe directly with separate argv', () => {
  const resolve=factory();
  const {args,command}=resolve(config);
  assert.equal(command,'wsl.exe');
  assert.deepEqual(args,['--distribution','Ubuntu Dev','--exec','/opt/rr-dotnet/cli/rr-dotnet','dap']);
  const trace='/mnt/c/recordings with spaces/rr';
  const cli='/opt/tools A/rr-dotnet',workDir='/scratch/literal $(echo no)';
  const desc=resolve({request:'attach',trace,remote:{...remote,cli,workDir}});
  assert.deepEqual(desc.args,['--distribution','Ubuntu Dev','--exec',cli,'dap','--work-dir',workDir]);
  assert.deepEqual(config.sourceFileMap,{'/home/dev/src':'C:\\src tree'});
});
test('WSL bridge requires Windows, trust, POSIX paths and a distro name, not a command', () => {
  assert.throws(()=>factory('linux')(config),/Windows extension host/);
  assert.throws(()=>factory('win32',false)(config),/trusted workspace/);
  const resolve=factory();
  for(const history of ['C:\\data\\index','relative','\\\\wsl.localhost\\Ubuntu\\tmp','/data\n']) assert.throws(()=>resolve({...config,history}),/POSIX/);
  for(const target of ['-d','../debian','foo;bad','name\n','trailing ','', 'a'.repeat(254)]) assert.throws(()=>resolve({...config,remote:{...remote,target}}));
  for(const bad of [{cli:'C:\\rr'},{workDir:'~'},{container:'bad'},{namespace:'bad'},{exec:'bash'}]) assert.throws(()=>resolve({...config,remote:{...remote,...bad}}));
});
test('WSL handoff retains distro and Windows source mappings while using the POSIX trace sibling',async()=>{
  let next;
  await liveLauncher({startDebugging:async(_,x)=>{next=x;return true;}},{configuration:config},'win32')(135);
  assert.deepEqual(next.sourceFileMap,config.sourceFileMap); assert.deepEqual(next.remote,remote);
  assert.equal(next.trace,'/home/dev/app/rr'); assert.equal(next.event,'135');
  assert.equal(factory()(next).command,'wsl.exe');
});
