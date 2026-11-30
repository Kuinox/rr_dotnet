'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const {validate,runProcess} = require('../record');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const token = {isCancellationRequested:false,onCancellationRequested:() => ({dispose(){}})};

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
