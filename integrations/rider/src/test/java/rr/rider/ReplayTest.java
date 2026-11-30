package rr.rider;

import com.redhat.devtools.lsp4ij.dap.DebugMode;
import org.eclipse.lsp4j.debug.*;
import org.eclipse.lsp4j.debug.services.IDebugProtocolServer;
import org.junit.Test;
import java.util.*;
import java.util.concurrent.CompletableFuture;
import static org.junit.Assert.*;

public class ReplayTest {
    @Test public void indexedLaunchOnlyUsesCli() throws Exception {
        var factory = new ReplayFactory.History();
        var preset = factory.getLaunchConfigurations().getFirst();
        assertTrue(factory.canRun("Debug"));
        assertFalse(factory.canRun("Run"));
        assertEquals(DebugMode.LAUNCH, preset.getType());
        assertEquals(List.of("/with spaces/cli", "dap"), factory.command(preset.getContent(), Map.of("RR_DOTNET_CLI", "/with spaces/cli")));
        assertThrows(com.intellij.execution.ExecutionException.class, () -> factory.command(ReplayFactory.Backend.LIVE.preset, Map.of()));
        assertThrows(com.intellij.execution.ExecutionException.class, () -> factory.command("{\"history\":\"h\",\"trace\":\"r\"}", Map.of()));
    }
    @Test public void liveLaunchOnlyUsesDotnetAndPublishedDll() throws Exception {
        var factory = new ReplayFactory.Live();
        var preset = factory.getLaunchConfigurations().getFirst();
        var dll = java.nio.file.Files.createTempFile("adapter with spaces", ".dll");
        try {
            var env = Map.of("RR_DOTNET_ADAPTER_DLL", dll.toString(), "RR_DOTNET_CLI", "wrong-cli");
            assertEquals(List.of("dotnet", dll.toString()), factory.command(preset.getContent(), env));
            assertThrows(com.intellij.execution.ExecutionException.class, () -> factory.command(ReplayFactory.Backend.HISTORY.preset, env));
            assertThrows(com.intellij.execution.ExecutionException.class, () -> factory.command(preset.getContent(), Map.of()));
        } finally { java.nio.file.Files.delete(dll); }
    }
    @Test public void shortFilteredPagesUseServerCursorNotPageSize() {
        var result = com.google.gson.JsonParser.parseString("""
                {"currentId":2,"hasMore":true,"hits":[{"id":67},{"id":20000000001}]}
                """).getAsJsonObject();
        var page = TimelinePage.read(result, 41);
        assertTrue(page.hasMore());
        assertEquals(2, page.currentId());
        assertEquals(20000000001L, page.hits().getLast().get("id").getAsLong());
        assertThrows(IllegalArgumentException.class, () -> TimelinePage.read(result, 67));
        result.add("hits", new com.google.gson.JsonArray());
        assertThrows(IllegalArgumentException.class, () -> TimelinePage.read(result, 67));
        result.addProperty("hasMore", false);
        assertFalse(TimelinePage.read(result, 67).hasMore());
    }
    @Test public void reverseRequestsUseActiveDapThread() {
        var calls = new ArrayList<String>();
        var server = new IDebugProtocolServer() {
            @Override public CompletableFuture<Void> stepBack(StepBackArguments args) {
                calls.add("stepBack:" + args.getThreadId()); return CompletableFuture.completedFuture(null);
            }
            @Override public CompletableFuture<Void> reverseContinue(ReverseContinueArguments args) {
                calls.add("reverseContinue:" + args.getThreadId()); return CompletableFuture.completedFuture(null);
            }
        };
        new ReverseAction.StepBack().send(server, 17).join();
        new ReverseAction.Continue().send(server, 42).join();
        assertEquals(List.of("stepBack:17", "reverseContinue:42"), calls);
    }
}
