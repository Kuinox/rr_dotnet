package rr.rider;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import com.intellij.execution.ExecutionException;
import com.intellij.execution.configurations.GeneralCommandLine;
import com.intellij.execution.configurations.RunConfigurationOptions;
import com.intellij.execution.executors.DefaultDebugExecutor;
import com.intellij.execution.process.ProcessHandler;
import com.intellij.execution.runners.ExecutionEnvironment;
import com.redhat.devtools.lsp4ij.dap.DebugMode;
import com.redhat.devtools.lsp4ij.dap.DAPDebugProcess;
import com.redhat.devtools.lsp4ij.dap.client.DAPClient;
import com.redhat.devtools.lsp4ij.settings.ServerTrace;
import com.redhat.devtools.lsp4ij.dap.LaunchConfiguration;
import com.redhat.devtools.lsp4ij.dap.configurations.DAPRunConfigurationOptions;
import com.redhat.devtools.lsp4ij.dap.descriptors.*;
import org.jetbrains.annotations.NotNull;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;

/** Each native server registration starts exactly one backend; never dispatch on trace data. */
public abstract class ReplayFactory extends DebugAdapterDescriptorFactory {
    enum Backend {
        HISTORY("rr-dotnet-history", "history", "Indexed managed history", """
                {"type":"rr-dotnet","request":"launch","name":"Inspect history","history":"/absolute/path/to/history.sqlite"}
                """),
        LIVE("rr-dotnet-live", "trace", "Linux rr replay", """
                {"type":"rr-dotnet","request":"launch","name":"Replay trace","trace":"/absolute/path/to/trace","event":5000}
                """);
        final String id, key, title, preset;
        Backend(String id, String key, String title, String preset) {
            this.id = id; this.key = key; this.title = title; this.preset = preset;
        }
    }
    final Backend backend;
    private ReplayFactory(Backend backend) { this.backend = backend; }
    public static final class History extends ReplayFactory { public History() { super(Backend.HISTORY); } }
    public static final class Live extends ReplayFactory { public Live() { super(Backend.LIVE); } }

    @Override public boolean canRun(@NotNull String executorId) {
        return DefaultDebugExecutor.EXECUTOR_ID.equals(executorId);
    }
    @Override public List<LaunchConfiguration> getLaunchConfigurations() {
        return List.of(new LaunchConfiguration(backend.key, backend.title, backend.preset, DebugMode.LAUNCH));
    }

    List<String> command(String json, Map<String,String> env) throws ExecutionException {
        JsonObject launch;
        try { launch = JsonParser.parseString(json).getAsJsonObject(); }
        catch (RuntimeException e) { throw new ExecutionException("Expected launch parameters as a JSON object", e); }
        var path = launch.get(backend.key);
        if (path == null || !path.isJsonPrimitive() || !path.getAsJsonPrimitive().isString() || path.getAsString().isBlank()
                || (backend == Backend.HISTORY ? launch.has("trace") || launch.has("traceDir") : launch.has("history")))
            throw new ExecutionException("Choose the matching rr .NET server and specify only '" + backend.key + "' as the recording path");
        if (backend == Backend.HISTORY) return List.of(env.getOrDefault("RR_DOTNET_CLI", "rr-dotnet"), "dap");
        String dll = env.get("RR_DOTNET_ADAPTER_DLL");
        if (dll == null || !Path.of(dll).isAbsolute() || !Files.isRegularFile(Path.of(dll)))
            throw new ExecutionException("Set RR_DOTNET_ADAPTER_DLL in Rider's environment to the absolute path of the published RrDotNet.Dap.dll");
        return List.of("dotnet", dll);
    }

    @Override public DebugAdapterDescriptor createDebugAdapterDescriptor(
            @NotNull RunConfigurationOptions options, @NotNull ExecutionEnvironment environment) {
        return new DefaultDebugAdapterDescriptor(options, environment, getServerDefinition()) {
            @Override public DAPClient createClient(DAPDebugProcess process, Map<String,Object> args,
                        boolean debug, DebugMode mode, ServerTrace trace, DAPClient parent) {
                if (backend == Backend.HISTORY) return new TimelineClient(process, args, debug, mode, trace, parent);
                return super.createClient(process, args, debug, mode, trace, parent);
            }
            @Override public ProcessHandler startServer() throws ExecutionException {
                if (!(options instanceof DAPRunConfigurationOptions dap) || dap.getDebugMode() != DebugMode.LAUNCH)
                    throw new ExecutionException("Use a Debug Adapter Protocol Launch configuration");
                var argv = command(dap.getLaunchConfiguration(), System.getenv());
                return startServer(new GeneralCommandLine(argv).withWorkDirectory(environment.getProject().getBasePath()));
            }
        };
    }
}
