using System;
using System.ComponentModel.Design;
using System.Runtime.InteropServices;
using System.Threading;
using Microsoft.VisualStudio.Shell;
using Task = System.Threading.Tasks.Task;

namespace RrDotNet.VisualStudio
{
    [PackageRegistration(UseManagedResourcesOnly = true, AllowsBackgroundLoading = true)]
    [ProvideMenuResource("Menus.ctmenu", 1)]
    [ProvideToolWindow(typeof(TimelineWindow))]
    [Guid("F53BEB3B-1CEE-4F7B-B6B7-07D4F1A5DCA5")]
    public sealed class TimelinePackage : AsyncPackage
    {
        protected override async Task InitializeAsync(CancellationToken token, IProgress<ServiceProgressData> progress)
        {
            var menus = (IMenuCommandService)await GetServiceAsync(typeof(IMenuCommandService));
            await JoinableTaskFactory.SwitchToMainThreadAsync(token);
            var id = new CommandID(new Guid("DA3DE0F6-1981-4BF9-A149-9B62C372D08B"), 0x0100);
            menus.AddCommand(new MenuCommand((_, __) => JoinableTaskFactory.RunAsync(async () =>
            {
                await ShowToolWindowAsync(typeof(TimelineWindow), 0, true, DisposalToken);
            }).FileAndForget("rr-dotnet/ShowTimeline"), id));
        }
    }

    [Guid("FEA3257C-F023-40BD-A726-57956642D4CE")]
    public sealed class TimelineWindow : ToolWindowPane
    {
        public TimelineWindow() : base(null)
        {
            Caption = "rr .NET Timeline";
            Content = new TimelineView();
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing) ((TimelineView)Content)?.Dispose();
            base.Dispose(disposing);
        }
    }
}
