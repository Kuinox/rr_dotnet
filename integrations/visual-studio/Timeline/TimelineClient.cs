using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.InteropServices;
using System.Threading;
using System.Threading.Tasks;
using Microsoft.VisualStudio.Debugger.DebugAdapterHost.Interfaces;
using Microsoft.VisualStudio.Shared.VSCodeDebugProtocol.Messages;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

namespace RrDotNet.VisualStudio
{
    // Created once per debugged indexed process, by the Debug Adapter Host's
    // CustomProtocolExtension registration (not by the tool window).
    [Guid("A9FCBA58-58B9-4B06-A484-7BF7E59DE877")]
    public sealed class IndexedProtocolExtension : ICustomProtocolExtension
    {
        private static readonly object Gate = new object();
        private static readonly HashSet<IndexedProtocolExtension> Sessions = new HashSet<IndexedProtocolExtension>();
        private IDebugAdapterHostEvents events;
        private IProtocolHostOperations operations;
        private bool ended;
        internal event EventHandler Changed;
        private readonly CancellationTokenSource lifetime = new CancellationTokenSource();

        public void Initialize(IDebugAdapterHostContext context)
        {
            events = context.Events;
            events.DebuggingEnded += OnEnd;
            events.PreviewProtocolEvent += OnEvent;
            events.PreviewProtocolResponse += OnResponse;
        }

        public void RegisterCustomMessages(ICustomMessageRegistry registry, IProtocolHostOperations hostOperations)
        {
            lock (Gate)
            {
                if (ended) return;
                operations = hostOperations;
                Sessions.Add(this);
            }
        }

        internal static IndexedProtocolExtension SingleSession()
        {
            lock (Gate)
            {
                if (Sessions.Count == 0)
                    throw new InvalidOperationException("Start an indexed rr .NET debug session first (local or SSH), then connect.");
                if (Sessions.Count > 1)
                    throw new InvalidOperationException("Multiple indexed sessions are running. Keep one session open to connect unambiguously.");
                return Sessions.Single();
            }
        }

        private void OnEvent(object sender, PreviewProtocolEventEventArgs e)
        {
            if (e.Event is StoppedEvent || e.Event is BreakpointEvent)
                Changed?.Invoke(this, EventArgs.Empty);
        }

        private void OnResponse(object sender, PreviewProtocolResponseEventArgs e)
        {
            if (e.Response is SetBreakpointsResponse) Changed?.Invoke(this, EventArgs.Empty);
        }

        private void OnEnd(object sender, EventArgs e)
        {
            lock (Gate)
            {
                ended = true;
                operations = null;
                Sessions.Remove(this);
            }
            lifetime.Cancel();
            events.DebuggingEnded -= OnEnd;
            events.PreviewProtocolEvent -= OnEvent;
            events.PreviewProtocolResponse -= OnResponse;
            Changed?.Invoke(this, EventArgs.Empty);
        }

        internal async Task<JObject> SendAsync(string command, JObject args, CancellationToken window)
        {
            IProtocolHostOperations host;
            lock (Gate) host = operations;
            if (host == null) throw new InvalidOperationException("This indexed session has ended. Connect again.");
            if (command != "rr/timeline" && command != "rr/overview" && command != "rr/seek")
                throw new ArgumentException("Unsupported timeline request.", nameof(command));
            using (var timeout = CancellationTokenSource.CreateLinkedTokenSource(lifetime.Token, window))
            {
                var completion = new TaskCompletionSource<JObject>(TaskCreationOptions.RunContinuationsAsynchronously);
                timeout.CancelAfter(TimeSpan.FromSeconds(60));
                using (timeout.Token.Register(() => completion.TrySetCanceled()))
                {
                    var request = new HistoryRequest(command, args);
                    host.SendRequest(request,
                        (_, body) => completion.TrySetResult(JObject.FromObject(body)),
                        (_, error) => completion.TrySetException(error));
                    return await completion.Task.ConfigureAwait(false);
                }
            }
        }
    }

    // The VS debug protocol library owns framing, request IDs, response errors,
    // and delivery to the running debug session. No private socket/process here.
    internal sealed class HistoryRequest : DebugRequestWithResponse<JObject, HistoryResponse>
    {
        public HistoryRequest(string command, JObject args) : base(command)
        {
            foreach (var p in args.Properties()) Args.Add(p.Name, p.Value.DeepClone());
        }
    }

    internal sealed class HistoryResponse : ResponseBody
    {
        [JsonExtensionData] public IDictionary<string, JToken> Fields { get; set; }
    }

    internal sealed class TimelineClient : IDisposable
    {
        private readonly IndexedProtocolExtension session;
        private readonly CancellationTokenSource closed = new CancellationTokenSource();
        internal static TimelineClient Connect() => new TimelineClient(IndexedProtocolExtension.SingleSession());
        private TimelineClient(IndexedProtocolExtension session) { this.session = session; }
        public event EventHandler Changed
        {
            add { session.Changed += value; }
            remove { session.Changed -= value; }
        }
        public Task<JObject> RequestAsync(string command, JObject args) => session.SendAsync(command, args, closed.Token);
        public void Dispose() => closed.Cancel(); // disconnect this pane, not the debugger
    }
}
