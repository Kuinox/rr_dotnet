package rr.rider;

import com.intellij.openapi.actionSystem.*;
import com.intellij.openapi.application.ApplicationManager;
import com.intellij.openapi.ui.MessageType;
import com.intellij.xdebugger.XDebugSession;
import com.intellij.xdebugger.XDebuggerManager;
import com.redhat.devtools.lsp4ij.dap.client.DAPSuspendContext;
import org.eclipse.lsp4j.debug.*;
import org.eclipse.lsp4j.debug.services.IDebugProtocolServer;
import org.jetbrains.annotations.NotNull;
import java.util.concurrent.CompletableFuture;

/** Act on the active rr replay only, never on Rider's normal .NET debugger. */
public abstract class ReverseAction extends AnAction {
    private static XDebugSession session(AnActionEvent event) {
        var project = event.getProject();
        if (project == null) return null;
        var s = XDebuggerManager.getInstance(project).getCurrentSession();
        if (s == null || !(s.getSuspendContext() instanceof DAPSuspendContext context)
                || context.getThreadId() == null || context.getClient().getDebugProtocolServer() == null
                || !(context.getClient().getServerDescriptor().getServerDefinition() != null &&
                     context.getClient().getServerDescriptor().getServerDefinition().getFactory() instanceof ReplayFactory)) return null;
        return s;
    }

    @Override public @NotNull ActionUpdateThread getActionUpdateThread() { return ActionUpdateThread.BGT; }
    @Override public void update(@NotNull AnActionEvent e) { e.getPresentation().setEnabledAndVisible(session(e) != null); }
    @Override public void actionPerformed(@NotNull AnActionEvent e) {
        var s = session(e);
        if (s == null || !(s.getSuspendContext() instanceof DAPSuspendContext ctx)) return;
        s.sessionResumed(); // invalidate stale frames before a fast adapter can deliver the next stopped event
        try {
            send(ctx.getClient().getDebugProtocolServer(), ctx.getThreadId()).whenComplete((ignored, error) -> {
                if (error != null) ApplicationManager.getApplication().invokeLater(() -> failed(s, ctx, error));
            });
        } catch (RuntimeException error) { failed(s, ctx, error); }
    }

    private static void failed(XDebugSession s, DAPSuspendContext ctx, Throwable error) {
        if (!s.isStopped()) {
            if (s.getSuspendContext() == null) s.positionReached(ctx);
            s.reportMessage("Reverse request failed: " + error.getMessage(), MessageType.ERROR);
        }
    }
    abstract CompletableFuture<?> send(IDebugProtocolServer server, int thread);

    public static final class StepBack extends ReverseAction {
        @Override CompletableFuture<?> send(IDebugProtocolServer server, int thread) {
            var args = new StepBackArguments(); args.setThreadId(thread); return server.stepBack(args);
        }
    }
    public static final class Continue extends ReverseAction {
        @Override CompletableFuture<?> send(IDebugProtocolServer server, int thread) {
            var args = new ReverseContinueArguments(); args.setThreadId(thread); return server.reverseContinue(args);
        }
    }
}
