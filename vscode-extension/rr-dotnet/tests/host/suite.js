'use strict';
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');
const vscode = require('vscode');

async function run() {
  const extension = vscode.extensions.getExtension('kuinox.rr-dotnet');
  assert(extension, 'Installed extension not found');
  assert.equal(fs.realpathSync(extension.extensionPath), fs.realpathSync(process.env.RR_TEST_EXT));
  const folder = vscode.workspace.workspaceFolders[0];
  const source = vscode.Uri.joinPath(folder.uri, 'Score.cs');
  const breakpoint = new vscode.SourceBreakpoint(new vscode.Location(source, new vscode.Position(1, 0)));
  const frames = [];
  let session;
  const tracker = vscode.debug.registerDebugAdapterTrackerFactory('rr-dotnet', {
    createDebugAdapterTracker(s) { session = s; return {onDidSendMessage: m => frames.push(m)}; }
  });
  async function expectFrame(from, accept, description) {
    const deadline = Date.now() + 12000;
    do {
      const match = frames.slice(from).find(accept);
      if (match) return match;
      await new Promise(r => setTimeout(r, 25));
    } while (Date.now() < deadline);
    throw Error(`Missing ${description}: ${JSON.stringify(frames)}`);
  }
  const stopped = reason => m => m.type === 'event' && m.event === 'stopped' && m.body.reason === reason;
  try {
    vscode.debug.addBreakpoints([breakpoint]);
    assert(await vscode.debug.startDebugging(folder, { type:'rr-dotnet', request:'launch', name:'Installed history host test', history:vscode.Uri.joinPath(folder.uri,'history.sqlite').fsPath }));
    assert(extension.isActive, 'Debugger contribution did not activate');
    await expectFrame(0, m => m.type === 'response' && m.command === 'setBreakpoints' && m.success && m.body.breakpoints.some(b => b.verified && b.line === 2), 'verified line breakpoint');
    const entry = await expectFrame(0, stopped('entry'),'entry stop');
    const query = args => session.customRequest('rr/timeline', args);
    let page = await query({file:source.fsPath,line:2,variable:'n',limit:1});
    assert.deepEqual([page.currentId,page.hits[0].id,page.hits[0].values.n,page.hasMore], [1,2,'1',true]);
    page = await query({file:source.fsPath,line:2,variable:'n',limit:1,after:2});
    assert.deepEqual([page.hits[0].id,page.hits[0].values.n,page.hasMore],[4,'3',false]);
    async function move(command,args,reason,id) {
      const offset = frames.length;
      await session.customRequest(command,args);
      await expectFrame(offset,stopped(reason),`${command} stop`);
      assert.equal((await query({limit:1})).currentId,id,command);
    }
    const thread = {threadId:entry.body.threadId};
    await move('continue',thread,'breakpoint',2);
    await move('rr/seek',{id:5},'goto',5);
    await move('reverseContinue',thread,'breakpoint',4);
    await move('stepBack',thread,'step',3);
    const stack = await session.customRequest('stackTrace',thread);
    assert.equal(stack.stackFrames[0].line,3);
    await vscode.debug.stopDebugging(session);
    const oldId = session.id;
    const offset = frames.length;
    const project = path.join(folder.uri.fsPath, 'Managed App');
    const app = path.join(project, 'bin', 'Debug', 'net10.0', 'Managed.dll');
    const output = path.join(folder.uri.fsPath, 'Recorded Bundle');
    assert.ok(vscode.workspace.isTrusted, 'Recording requires a trusted workspace');
    assert.ok(fs.statSync(path.join(extension.extensionPath, 'runtime', 'cli', 'rr-dotnet')).isFile());
    assert.ok(!fs.existsSync(output), 'Recording must create a new bundle');
    assert.equal(await vscode.commands.executeCommand('rr-dotnet.recordHistory', {app, output, mode:'managed-only'}), true, 'Integrated recording command failed');
    assert.ok(fs.statSync(path.join(output, 'history.sqlite')).size > 0);
    await expectFrame(offset, stopped('entry'), 'entry in newly recorded history');
    assert.notEqual(session.id, oldId);
    const recordedSource = path.join(project, 'Program.cs');
    const capture = await query({file:recordedSource, line:3, variable:'score', limit:10});
    assert.equal(capture.hits.length, 1, 'Expected one hit at WriteLine(score)');
    const hit = capture.hits[0];
    assert.equal(hit.values.score, '12');
    assert.equal(hit.event, null, 'Managed-only capture must not claim an rr event');
    await move('rr/seek', {id:hit.id}, 'goto', hit.id);
    const capturedStack = await session.customRequest('stackTrace', {threadId:hit.thread});
    assert.equal(capturedStack.stackFrames[0].source.path, recordedSource);
    assert.equal(capturedStack.stackFrames[0].line, 3);
    fs.writeFileSync(process.env.RR_TEST_RESULT,JSON.stringify({vscode:vscode.version,verifiedLine:2,filteredHits:[2,4],stopIds:[1,2,5,4,3],finalStackLine:3,
      recorded:{mode:'managed-only',file:'Program.cs',line:3,score:hit.values.score,hit:hit.id}}));
  } finally {
    if (session) await vscode.debug.stopDebugging(session);
    vscode.debug.removeBreakpoints([breakpoint]);
    tracker.dispose();
  }
}
module.exports = { run };
