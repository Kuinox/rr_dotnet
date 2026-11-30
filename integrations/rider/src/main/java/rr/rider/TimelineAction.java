package rr.rider;

import com.intellij.openapi.actionSystem.*;
import com.intellij.openapi.project.Project;
import com.intellij.xdebugger.*;
import com.redhat.devtools.lsp4ij.dap.client.DAPSuspendContext;
import org.jetbrains.annotations.NotNull;

public final class TimelineAction extends AnAction {
    record Stop(Project project, XDebugSession session, DAPSuspendContext context, TimelineServer server) {
        boolean current() {
            return !project.isDisposed() && !session.isStopped() && session.isSuspended()
                    && XDebuggerManager.getInstance(project).getCurrentSession() == session
                    && session.getSuspendContext() == context;
        }
    }
    private static Stop stop(Project p) {
        if (p == null || p.isDisposed()) return null;
        var s = XDebuggerManager.getInstance(p).getCurrentSession();
        if (s == null || !s.isSuspended() || !(s.getSuspendContext() instanceof DAPSuspendContext ctx)
                || !(ctx.getClient() instanceof TimelineClient c) || !(c.getDebugProtocolServer() instanceof TimelineServer api)) return null;
        return new Stop(p, s, ctx, api);
    }
    @Override public @NotNull ActionUpdateThread getActionUpdateThread() { return ActionUpdateThread.BGT; }
    @Override public void update(@NotNull AnActionEvent e) { e.getPresentation().setEnabledAndVisible(stop(e.getProject()) != null); }
    @Override public void actionPerformed(@NotNull AnActionEvent e) {
        var stop = stop(e.getProject());
        if (stop != null) new TimelineDialog(stop).show();
    }
}
