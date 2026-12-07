import io.gavio.controlplane.ControlPlaneClient;
import io.gavio.controlplane.ControlPlaneOptions;
import io.gavio.json.Json;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.nio.file.Path;
import java.util.Map;

/** Load seeded enterprise policy with the Java SDK control-plane client. */
public final class EnterpriseAdminV2Demo {
    @SuppressWarnings("unchecked")
    public static void main(String[] args) throws Exception {
        Process server = new ProcessBuilder("node", "control-plane.mjs")
                .redirectError(ProcessBuilder.Redirect.INHERIT)
                .start();
        try (BufferedReader reader = new BufferedReader(new InputStreamReader(server.getInputStream()))) {
            String line = reader.readLine();
            if (line == null) throw new IllegalStateException("local control plane exited before it was ready");
            Map<String, Object> startup = Json.parseObject(line);
            String url = String.valueOf(startup.get("url"));
            String runtimeKey = String.valueOf(startup.get("runtimeKey"));
            String policySource = String.valueOf(startup.get("policySource"));
            ControlPlaneClient client = new ControlPlaneClient(ControlPlaneOptions.builder(url, runtimeKey, policySource)
                    .cachePath(Path.of(".gavio-control-plane-cache.json"))
                    .failMode("closed")
                    .timeoutMillis(2000)
                    .build());
            Map<String, Object> config = client.loadConfig();
            Map<String, Object> cache = (Map<String, Object>) config.get("cache");
            Map<String, Object> policy = (Map<String, Object>) config.get("policy");
            Map<String, Object> rollout = (Map<String, Object>) config.get("rollout");
            if (!"control_plane".equals(cache.get("loadedFrom"))) {
                throw new IllegalStateException("SDK client did not load config from the running control plane");
            }
            System.out.println("source : " + cache.get("loadedFrom"));
            System.out.println("policy : " + config.get("policySource") + " -> " + policy.get("id"));
            System.out.println("rollout: " + rollout.get("status"));
            System.out.println("budgets: " + ((java.util.List<?>) config.get("budgets")).size());
        } finally {
            server.destroy();
            if (!server.waitFor(5, java.util.concurrent.TimeUnit.SECONDS)) {
                server.destroyForcibly();
                server.waitFor();
            }
        }
    }
}
