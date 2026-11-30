package rr.rider;

import com.google.gson.JsonObject;
import java.nio.file.Path;
import java.util.Map;
import java.util.concurrent.*;
import org.eclipse.lsp4j.debug.*;
import org.eclipse.lsp4j.debug.services.IDebugProtocolClient;
import org.eclipse.lsp4j.jsonrpc.debug.DebugLauncher;

/** Tests the plugin's packaged protocol interface against a real (at least two-hit) index. */
public class TimelineWireSmoke {
    public static void main(String[] args) throws Exception {
        if (args.length != 2) throw new IllegalArgumentException("usage: TimelineWireSmoke /abs/cli/rr-dotnet /abs/history.sqlite");
        var history = Path.of(args[1]).toRealPath();
        var process = new ProcessBuilder(Path.of(args[0]).toRealPath().toString(), "dap")
                .redirectError(ProcessBuilder.Redirect.INHERIT).start();
        var pool = Executors.newCachedThreadPool();
        var stops = new LinkedBlockingQueue<String>();
        var initialized = new CountDownLatch(1);
        var client = new IDebugProtocolClient() {
            @Override public void initialized() { initialized.countDown(); }
            @Override public void stopped(StoppedEventArguments event) { stops.offer(event.getReason()); }
            @Override public void terminated(TerminatedEventArguments ignored) { }
        };
        try {
            var launcher = new DebugLauncher.Builder<TimelineServer>()
                    .setRemoteInterface(TimelineServer.class).setLocalService(client).setExecutorService(pool)
                    .setInput(process.getInputStream()).setOutput(process.getOutputStream()).create();
            launcher.startListening();
            var server = launcher.getRemoteProxy();
            var init = new InitializeRequestArguments();
            init.setAdapterID("rr-dotnet");
            await(server.initialize(init));
            await(server.launch(Map.of("history", history.toString())));
            require(initialized.await(10, TimeUnit.SECONDS), "no initialized event");
            await(server.configurationDone(new ConfigurationDoneArguments()));
            require("entry".equals(stops.poll(10, TimeUnit.SECONDS)), "no entry stop");
            JsonObject overview = await(server.overview(Map.of()));
            require(!overview.getAsJsonArray("buckets").isEmpty(), "missing overview buckets");
            long first = overview.get("currentId").getAsLong();
            JsonObject page = await(server.timeline(Map.of("after", first, "limit", 1)));
            require(page.get("currentId").getAsLong() == first, "paging moved cursor");
            long next = page.getAsJsonArray("hits").get(0).getAsJsonObject().get("id").getAsLong();
            require(next > first, "expected another hit");
            require(await(server.seek(Map.of("id", next))).get("currentId").getAsLong() == next, "seek rejected");
            require("goto".equals(stops.poll(10, TimeUnit.SECONDS)), "seek did not produce a stopped event");
            require(await(server.overview(Map.of())).get("currentId").getAsLong() == next, "cursor did not move");
            await(server.disconnect(new DisconnectArguments()));
            System.out.printf("Packaged timeline wire test passed: overview, page, seek %d -> %d, goto stop.%n", first, next);
        } finally {
            process.getOutputStream().close();
            if (!process.waitFor(2, TimeUnit.SECONDS)) process.destroyForcibly();
            pool.shutdownNow();
        }
    }
    private static <T> T await(CompletableFuture<T> f) throws Exception { return f.get(10, TimeUnit.SECONDS); }
    private static void require(boolean ok, String message) { if (!ok) throw new AssertionError(message); }
}
