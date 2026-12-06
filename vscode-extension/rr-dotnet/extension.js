'use strict';

const path = require('node:path');
const { Timeline } = require('./timeline');
const { html } = require('./webview');
const { register } = require('./descriptor');

// Reopen only the trace in the same recording bundle, never a path supplied by
// the webview or the history database. The live session is independent of history.
function liveLauncher(debug, session, platform = process.platform) {
  const history = session.configuration.history;
  const remote = session.configuration.remote;
  if (typeof history !== 'string' || !history || (!remote && platform !== 'linux')) return undefined;
  const trace = remote ? path.posix.join(path.posix.dirname(history), 'rr')
    : path.resolve(session.workspaceFolder?.uri.fsPath || '.', path.dirname(history), 'rr');
  return async event => {
    if (!Number.isSafeInteger(event) || event < 1) throw new Error('This hit has no usable rr event.');
    const started = await debug.startDebugging(session.workspaceFolder, {
      type: 'rr-dotnet', request: 'launch', name: `Live rr · event ${event}`, trace, event: String(event), ...(remote ? {remote: {...remote}} : {}),
      ...(session.configuration.sourceFileMap ? {sourceFileMap: {...session.configuration.sourceFileMap}} : {})
    });
    if (!started) throw new Error(`Could not open ${trace} at rr event ${event}. See the Debug Console.`);
  };
}

function activate(context) {
  const vscode = require('vscode');
  register(vscode, context);
  require('./record').registerRecording(vscode, context);
  const panels = new Map();
  const opened = new Set();
  const supported = session => session?.type === 'rr-dotnet';

  function open(session) {
    opened.add(session.id);
    const existing = panels.get(session.id);
    if (existing) return existing.panel.reveal(vscode.ViewColumn.Beside);
    const panel = vscode.window.createWebviewPanel('rr-dotnet.timeline', `Timeline · ${session.name}`,
      vscode.ViewColumn.Beside, { enableScripts: true, retainContextWhenHidden: true,
        localResourceRoots: [vscode.Uri.joinPath(context.extensionUri, 'media')] });
    const timeline = new Timeline(session, message => panel.webview.postMessage(message), liveLauncher(vscode.debug, session));
    panels.set(session.id, { panel, timeline });
    const messages = panel.webview.onDidReceiveMessage(message => timeline.receive(message));
    panel.onDidDispose(() => { timeline.dispose(); messages.dispose(); panels.delete(session.id); });
    panel.webview.html = html(panel.webview, vscode, context.extensionUri);
  }

  async function openHistory() {
    const files = await vscode.window.showOpenDialog({ title: 'Open indexed execution history',
      openLabel: 'Debug history', canSelectMany: false, canSelectFolders: false });
    if (!files?.length) return;
    const history = files[0].fsPath;
    const started = await vscode.debug.startDebugging(vscode.workspace.getWorkspaceFolder(files[0]), {
      name: `History · ${path.basename(history)}`, type: 'rr-dotnet', request: 'launch', history,
      openTimeline: true
    });
    if (!started) vscode.window.showWarningMessage('The indexed history session did not start. See the Debug Console for details.');
  }

  context.subscriptions.push(
    vscode.commands.registerCommand('rr-dotnet.openHistory', openHistory),
    vscode.commands.registerCommand('rr-dotnet.seekEvent', async () => {
      const session = vscode.debug.activeDebugSession;
      if (!supported(session) || session.configuration.history) return vscode.window.showInformationMessage('Select a live rr replay session to seek by rr event. For indexed history, seek from the timeline.');
      const event = await vscode.window.showInputBox({ prompt: 'Seek live replay to rr event number',
        validateInput: s => /^[1-9][0-9]{0,18}$/.test(s) && BigInt(s) <= 9223372036854775807n ? null : 'Enter a positive 64-bit rr event number.' });
      if (event === undefined) return;
      try { await session.customRequest('rr/seek', { event }); }
      catch (error) { vscode.window.showErrorMessage(`Could not seek live replay: ${error.message}`); }
    }),
    vscode.commands.registerCommand('rr-dotnet.openTimeline', async () => {
      const session = vscode.debug.activeDebugSession;
      if (supported(session) && session.configuration.history) return open(session);
      if (await vscode.window.showInformationMessage('The timeline requires an indexed history. A raw rr trace alone does not contain recorded source values.', 'Open history…')) return openHistory();
    }),
    // Standard stopped events (including step/reverse/seek) are not delivered via onDidReceiveDebugSessionCustomEvent.
    vscode.debug.registerDebugAdapterTrackerFactory('rr-dotnet', {
      createDebugAdapterTracker: session => ({ onDidSendMessage: message => {
        if (message.type === 'response' && message.command === 'setBreakpoints' && message.success) {
          panels.get(session.id)?.timeline.breakpointsChanged();
        }
        if (message.type !== 'event' || message.event !== 'stopped') return;
        if (!session.configuration.history) return;
        if (!panels.has(session.id) && session.configuration.openTimeline === true && !opened.has(session.id)) {
          open(session);
        }
        panels.get(session.id)?.timeline.stopped();
      } })
    }),
    vscode.debug.onDidTerminateDebugSession(session => {
      opened.delete(session.id); panels.get(session.id)?.timeline.end();
    }),
    { dispose() { for (const { panel } of panels.values()) panel.dispose(); } }
  );
}
module.exports = { activate, liveLauncher };
