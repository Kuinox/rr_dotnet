package rr.rider;

import com.redhat.devtools.lsp4ij.dap.DAPDebugProcess;
import com.redhat.devtools.lsp4ij.dap.DebugMode;
import com.redhat.devtools.lsp4ij.dap.client.DAPClient;
import com.redhat.devtools.lsp4ij.settings.ServerTrace;
import org.eclipse.lsp4j.jsonrpc.*;
import org.eclipse.lsp4j.jsonrpc.debug.DebugLauncher;
import java.io.*;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.function.UnaryOperator;

final class TimelineClient extends DAPClient {
    TimelineClient(DAPDebugProcess process, Map<String,Object> args, boolean debug, DebugMode mode,
                   ServerTrace trace, DAPClient parent) { super(process, args, debug, mode, trace, parent); }

    @Override protected Launcher<TimelineServer> createLauncher(UnaryOperator<MessageConsumer> wrapper,
                InputStream in, OutputStream out, ExecutorService executor) {
        return DebugLauncher.createLauncher(this, TimelineServer.class, in, out, executor, wrapper);
    }
}
