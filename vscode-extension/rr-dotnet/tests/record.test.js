'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const {validate,runProcess,registerRecording,recordingHost,recordingModes} = require('../record');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const token = {isCancellationRequested:false,onCancellationRequested:() => ({dispose(){}})};

test('WSL extension host, distro environment and kernel hints recommend managed-only; native Linux keeps rr first', () => {
  for (const [remote,env,release] of [['wsl',{},'6'],[undefined,{WSL_DISTRO_NAME:'Debian'},'6'],['ssh-remote',{},'6.6.87.2-microsoft-standard-WSL2']]) {
    const host=recordingHost(remote,'linux',env,release);
    assert.deepEqual(recordingModes(host.wsl).map(x=>x.mode),['managed-only','rr']);
  }
  assert.equal(recordingModes(recordingHost(undefined,'linux',{},'6.12-generic').wsl)[0].mode,'rr');
  assert.equal(recordingHost('wsl','win32',{},'Microsoft').wsl,false);
});

function recordingCommand(api, host, runner) {
  let command;
  api.commands={registerCommand:(id,fn)=>{assert.equal(id,'rr-dotnet.recordHistory'); command=fn; return {dispose(){}};}};
  api.window.createOutputChannel=()=>({clear(){},append(){},appendLine(){},show(){},dispose(){}});
  registerRecording(api,{subscriptions:[],asAbsolutePath:p=>p},host,runner);
  return command;
}

test('local Windows record offers the public WSL workflow without executing private commands', async () => {
  let accept=false; const opened=[];
  const api={workspace:{},env:{openExternal:url=>opened.push(url)},Uri:{parse:s=>s},window:{
    async showWarningMessage(text,action){assert.match(text,/WSL: Reopen Folder in WSL/);return accept? action:undefined;}
  }};
  const command=recordingCommand(api,{platform:'win32',wsl:false},assert.fail);
  assert.equal(await command(),false); assert.deepEqual(opened,[]);
  accept=true; assert.equal(await command(),false);
  assert.deepEqual(opened,['https://marketplace.visualstudio.com/items?itemName=ms-vscode-remote.remote-wsl']);
});

test('WSL picker explains PMU; managed-only uses its flag and explicit rr failure is never retried', async t => {
  const root=await fs.mkdtemp(path.join(os.tmpdir(),'wsl-record-')); t.after(()=>fs.rm(root,{recursive:true,force:true}));
  const build=path.join(root,'Debug'); await fs.mkdir(build);
  for(const name of ['App.dll','App.pdb','App.runtimeconfig.json']) await fs.writeFile(path.join(build,name),'');
  const app=path.join(build,'App.dll'), folder={uri:{fsPath:root}};
  let pick=0, launches=0; const runs=[], errors=[];
  const api={env:{remoteName:'wsl'},workspace:{isTrusted:true,workspaceFolders:[folder],getWorkspaceFolder:()=>folder},
    window:{showOpenDialog:async()=>[{fsPath:app}],showInputBox:async()=>path.join(root,`bundle${pick}`),
      showQuickPick:async(items,options)=>{assert.match(options.placeHolder,/WSL2.*PMU/);return items[pick];},
      showErrorMessage:m=>errors.push(m),withProgress:(_,work)=>work(null,token)},Uri:{file:s=>s},
    CancellationTokenSource:class {constructor(){this.token=token;} dispose(){}},ProgressLocation:{Notification:1},
    debug:{startDebugging:async()=>{launches++;return true;}}};
  const run=async(cmd,args,cwd)=>{runs.push(args);assert.equal(cwd,root);assert.equal(cmd,'python3');
    if(pick===1) throw Error('rr: PMU unavailable');
    const out=args[args.indexOf('--out')+1]; await fs.mkdir(out); await fs.writeFile(path.join(out,'history.sqlite'),'');};
  const command=recordingCommand(api,{platform:'linux',wsl:true},run);
  assert.equal(await command(),true); pick=1;
  assert.equal(await command(),false); assert.equal(launches,1); assert.deepEqual(errors,['rr: PMU unavailable']);
  assert.deepEqual(runs.map(args=>args.includes('--managed-only')),[true,false]);
});

test('validates a new bundle away from Debug outputs, including symlinks', async t => {
  const tmp = await fs.mkdtemp(path.join(os.tmpdir(),'rr record '));
  t.after(() => fs.rm(tmp,{recursive:true,force:true}));
  const dir=path.join(tmp,'Debug'), app=path.join(dir,'My App.dll');
  await fs.mkdir(dir); await fs.writeFile(app,'');
  const options={app,mode:'managed-only',output:path.join(tmp,'bundle')};
  await assert.rejects(validate(options),/runtimeconfig/);
  await fs.writeFile(app.slice(0,-4)+'.runtimeconfig.json','{}');
  await fs.writeFile(app.slice(0,-4)+'.pdb','');
  assert.deepEqual(await validate(options),options);
  await fs.symlink(dir,path.join(tmp,'alias'));
  await assert.rejects(validate({...options,output:path.join(tmp,'alias','out')}),/outside/);
  await fs.symlink('/nonexistent',options.output);
  await assert.rejects(validate(options),/already exists/);
});

test('uses literal arguments and propagates nonzero exits and missing executable', async () => {
  let out=''; const arg='space ; $(echo should-not-run)';
  await runProcess(process.execPath,['-e','process.stdout.write(process.argv[1])',arg],os.tmpdir(),token,s => out+=s);
  assert.equal(out,arg);
  await assert.rejects(runProcess(process.execPath,['-e','process.exit(9)'],os.tmpdir(),token,()=>{}),/code 9/);
  await assert.rejects(runProcess('/nonexistent-rr-test',[],os.tmpdir(),token,()=>{}),/ENOENT/);
});

test('cancels the process group including a spawned descendant', {timeout:10000,skip:process.platform!=='linux'}, async () => {
  let cancel, output='';
  const t={isCancellationRequested:false,onCancellationRequested:f=>{cancel=f;return {dispose(){}};}};
  const script=`const c=require('node:child_process').spawn(process.execPath,['-e',"process.on('SIGTERM',()=>{process.stdout.write('descendant cancelled\\\\n');process.exit(0)}); console.log('ready');setInterval(()=>{},1000)"],{stdio:'inherit'});`;
  await assert.rejects(runProcess(process.execPath,['-e',script],os.tmpdir(),t,s=>{output+=s;if(s.includes('ready'))cancel();}),/cancelled/);
  assert.match(output,/descendant cancelled/);
});
