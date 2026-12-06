'use strict';
const fs = require('node:fs/promises');
const path = require('node:path');
const {spawn} = require('node:child_process');

async function validate({app, output, mode}) {
  if (mode !== 'rr' && mode !== 'managed-only') throw Error('Choose rr or managed-only capture.');
  if (mode === 'rr' && process.arch !== 'x64') throw Error('Correlated rr capture requires x86-64 Linux.');
  if (typeof app !== 'string' || !path.isAbsolute(app) || !/\.dll$/i.test(app)) throw Error('Select an absolute path to a built application DLL.');
  app = await fs.realpath(app);
  for (const file of [app, app.slice(0,-4)+'.runtimeconfig.json', app.slice(0,-4)+'.pdb']) {
    if (!(await fs.stat(file).catch(() => null))?.isFile()) throw Error(`Missing ${file}. Build a Debug application with portable symbols first.`);
  }
  if (typeof output !== 'string' || !path.isAbsolute(output) || output.endsWith('/..') || output.endsWith('/.')) throw Error('Enter an absolute path to a new recording folder.');
  output = path.resolve(output);
  const parent = await fs.realpath(path.dirname(output));
  const directory = path.dirname(app);
  output = path.join(parent, path.basename(output));
  if (output === directory || output.startsWith(directory + path.sep)) throw Error('The output folder must be outside the application build directory.');
  try { await fs.lstat(output); throw Error('The output folder already exists. Choose a new name.'); }
  catch (e) { if (e.code !== 'ENOENT') throw e; }
  return {app,output,mode};
}

// Start a Linux process group: cancellation also terminates rr, dotnet and the
// recorded application. Never interpolate filenames into a shell command.
function runProcess(command, args, cwd, token, log) {
  return new Promise((resolve,reject) => {
    if (token.isCancellationRequested) return reject(Error('Recording cancelled.'));
    const child = spawn(command,args,{cwd, detached:true, shell:false, stdio:['ignore','pipe','pipe']});
    let cancelled = false, timer;
    const kill = signal => {
      if (child.pid) try { process.kill(-child.pid,signal); } catch (e) { if (e.code !== 'ESRCH') log(`${e.message}\n`); }
    };
    const cancel = () => {
      if (cancelled) return;
      cancelled = true; kill('SIGTERM');
      timer = setTimeout(() => kill('SIGKILL'),1500);
    };
    const sub = token.onCancellationRequested(cancel);
    if (token.isCancellationRequested) cancel();
    for (const pipe of [child.stdout,child.stderr]) { pipe.setEncoding('utf8'); pipe.on('data',log); }
    let error;
    child.on('error',e => { error=e; });
    child.on('close',(code,signal) => {
      sub.dispose(); clearTimeout(timer);
      if (cancelled) { kill('SIGKILL'); reject(Error('Recording cancelled. The partial output folder was retained.')); }
      else if (error) reject(error);
      else if (code !== 0) reject(Error(`Recording exited with ${signal || `code ${code}`}. Check the recording output; no debug session was opened.`));
      else resolve();
    });
  });
}

function recordingHost(remoteName, platform = process.platform, env = process.env, release = require('node:os').release()) {
  return {platform, wsl: platform === 'linux' && (remoteName === 'wsl' ||
    !!env.WSL_DISTRO_NAME || /microsoft|\bwsl\b/i.test(release))};
}

async function windowsRecordingHelp(vscode) {
  const action = 'View Microsoft WSL extension';
  const choice = await vscode.window.showWarningMessage('Recording runs on Linux. Install Microsoft’s WSL extension, then use the Command Palette: “WSL: Reopen Folder in WSL”. Install rr .NET in the WSL window and run Record History there.', action);
  if (choice === action) {
    await vscode.env.openExternal(vscode.Uri.parse('https://marketplace.visualstudio.com/items?itemName=ms-vscode-remote.remote-wsl'));
  }
}

function recordingModes(wsl) {
  const managed = {label:'Record managed history only',description:'No rr trace or native replay',mode:'managed-only'};
  const native = {label:'Record with rr',description:wsl ? 'Requires working Linux perf counters (PMU); errors do not fall back to managed-only' : 'Source history and native replay (default)',mode:'rr'};
  return wsl ? [managed,native] : [native,managed];
}

function registerRecording(vscode, context, host = recordingHost(vscode.env.remoteName), record = runProcess) {
  const {window, workspace} = vscode;
  const log = window.createOutputChannel('rr .NET Recording');
  let active = false, cancellation;
  context.subscriptions.push(log, {dispose(){ cancellation?.cancel(); }}, vscode.commands.registerCommand('rr-dotnet.recordHistory', async options => {
    if (host.platform === 'win32' && !vscode.env.remoteName) {
      await windowsRecordingHelp(vscode); return false;
    }
    if (host.platform !== 'linux' || !workspace.isTrusted || !workspace.workspaceFolders?.length) {
      window.showWarningMessage('Recording requires a trusted workspace on a Linux extension host.'); return false;
    }
    if (active) { window.showWarningMessage('An rr .NET recording is already in progress.'); return false; }
    active = true;
    try {
      if (!options) {
        const [dll] = await window.showOpenDialog({title:'Select built Debug application DLL',openLabel:'Select application',filters:{'Application DLL':['dll']},canSelectMany:false}) || [];
        if (!dll) return false;
        const folder = workspace.getWorkspaceFolder(dll) || workspace.workspaceFolders[0];
        const output = await window.showInputBox({prompt:'New recording folder (must not already exist)',value:path.join(folder.uri.fsPath,`recording-${Date.now()}`)});
        if (!output) return false;
        const mode = await window.showQuickPick(recordingModes(host.wsl),{title:'Recording mode',
          placeHolder:host.wsl ? 'Managed-only recommended: WSL2 often lacks the PMU counters rr needs.' : 'Select a capture mode'});
        if (!mode) return false;
        options = {app:dll.fsPath,output,mode:mode.mode};
      }
      const {app,output,mode} = await validate(options);
      const folder = workspace.getWorkspaceFolder(vscode.Uri.file(app)) || workspace.workspaceFolders[0];
      const script = context.asAbsolutePath('runtime/cli/rr-dotnet');
      const args = ['-E','-s',script,'record',...(mode === 'rr' ? [] : ['--managed-only']),'--out',output,app];
      log.clear(); log.appendLine(`Recording ${app}\nMode: ${mode}\nOutput: ${output}`); log.show(true);
      cancellation = new vscode.CancellationTokenSource();
      await window.withProgress({location:vscode.ProgressLocation.Notification,title:`Recording ${path.basename(app)} (${mode})`,cancellable:true}, async (_,token) => {
        const sub = token.onCancellationRequested(() => cancellation?.cancel());
        try { if (token.isCancellationRequested) cancellation.cancel(); await record('python3',args,folder.uri.fsPath,cancellation.token,s => log.append(s)); }
        finally { sub.dispose(); }
      });
      const history = path.join(output,'history.sqlite');
      if (!(await fs.stat(history)).isFile()) throw Error(`Recording did not create ${history}`);
      if (!await vscode.debug.startDebugging(folder,{type:'rr-dotnet',request:'launch',history,name:`History · ${path.basename(output)}`,openTimeline:true})) throw Error(`History saved to ${history}, but its debugger did not start.`);
      return true;
    } catch (e) {
      const message = e instanceof Error ? e.message : String(e);
      log.appendLine(message); window.showErrorMessage(message); return false;
    } finally { active=false; cancellation?.dispose(); cancellation=undefined; }
  }));
}
module.exports = {registerRecording,recordingHost,recordingModes,runProcess,validate};
