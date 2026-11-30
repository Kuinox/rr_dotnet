using Microsoft.VisualStudio.Debugger.DebugAdapterHost.Interfaces;
using Microsoft.VisualStudio.Shared.VSCodeDebugProtocol;
using Microsoft.VisualStudio.Shared.VSCodeDebugProtocol.Messages;

// Supply only the IDE lifecycle surface. Inherited SDK methods implement the
// registry and operations interfaces: no mock requests, responses or framing.
sealed class SmokeHost(Stream input, Stream output) : DebugProtocolHost(input, output, false),
    IProtocolHostOperations, ICustomMessageRegistry, IDebugAdapterHostContext, IDebugAdapterHostEvents
{
    public void SetInitializeRequestProperty(string key, object value) => throw new NotSupportedException();
    public IDebugAdapterHostEvents Events => this;
    public IDebugAdapterHostLogger Logger => throw new NotSupportedException();
    public T GetUserData<T>() => throw new NotSupportedException();
    public void SetUserData<T>(T data) => throw new NotSupportedException();
    public void End() => DebuggingEnded?.Invoke(this, EventArgs.Empty);
    public void Preview(DebugEvent evt) => PreviewProtocolEvent?.Invoke(this, new(MessageDirection.Incoming, evt));
    public event EventHandler DebuggingEnded;
    public event EventHandler<PreviewProtocolEventEventArgs> PreviewProtocolEvent;
#pragma warning disable CS0067 // Not emitted by the smoke host.
    public event EventHandler<AdapterCapabilitiesReceivedEventArgs> AdapterCapabilitiesReceived;
    public event EventHandler<DebugAdapterHostErrorEventArgs> DebugAdapterHostError;
    public event EventHandler<DebuggedProcessExitedEventArgs> DebuggedProcessExited;
    public event EventHandler<PreviewProtocolRequestEventArgs> PreviewProtocolRequest;
    public event EventHandler<PreviewProtocolResponseEventArgs> PreviewProtocolResponse;
#pragma warning restore CS0067
}
