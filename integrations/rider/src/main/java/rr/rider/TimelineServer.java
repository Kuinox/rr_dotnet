package rr.rider;

import com.google.gson.JsonObject;
import org.eclipse.lsp4j.debug.services.IDebugProtocolServer;
import org.eclipse.lsp4j.jsonrpc.services.JsonRequest;
import java.util.Map;
import java.util.concurrent.CompletableFuture;

/** The three indexed-history extensions on the existing DAP connection. */
public interface TimelineServer extends IDebugProtocolServer {
    @JsonRequest("rr/overview") CompletableFuture<JsonObject> overview(Map<String,Object> args);
    @JsonRequest("rr/timeline") CompletableFuture<JsonObject> timeline(Map<String,Object> args);
    @JsonRequest("rr/seek") CompletableFuture<JsonObject> seek(Map<String,Object> args);
}
