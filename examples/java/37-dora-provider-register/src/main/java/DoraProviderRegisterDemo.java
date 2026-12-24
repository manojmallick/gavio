import io.gavio.interceptors.pii.policy.DoraProviderRegister;
import io.gavio.json.Json;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

public final class DoraProviderRegisterDemo {

    private DoraProviderRegisterDemo() {}

    public static void main(String[] args) throws Exception {
        Path root = findRoot();
        Map<String, Object> register = Json.parseObject(
                Files.readString(root.resolve("test-vectors/compliance/provider-register.json")));
        List<Map<String, Object>> events = new ArrayList<>();
        for (String line : Files.readAllLines(root.resolve("test-vectors/compliance/provider-call-events.jsonl"))) {
            if (!line.isBlank()) events.add(Json.parseObject(line));
        }
        Map<String, Object> expected = Json.parseObject(
                Files.readString(root.resolve("test-vectors/compliance/provider-register-export.json")));
        if (!DoraProviderRegister.verify(register)) {
            throw new IllegalStateException("DORA provider register verification failed");
        }
        Map<String, Object> export = DoraProviderRegister.buildExport(
                expected.get("generatedAt").toString(), register, events);
        if (!DoraProviderRegister.verifyExport(export) || !export.equals(expected)) {
            throw new IllegalStateException("DORA provider register export differs from the shared cross-SDK vector");
        }
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> providers = (List<Map<String, Object>>) export.get("providers");
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> routeEvidence = (List<Map<String, Object>>) export.get("routeEvidence");
        @SuppressWarnings("unchecked")
        Map<String, Object> integrity = (Map<String, Object>) export.get("integrity");
        System.out.println("observed providers: " + providers.size());
        System.out.println("provider calls: " + routeEvidence.size());
        System.out.println("integrity: sha256:" + integrity.get("value"));
    }

    private static Path findRoot() {
        Path dir = Path.of("").toAbsolutePath();
        while (dir != null) {
            if (Files.isRegularFile(dir.resolve("test-vectors/compliance/provider-register.json"))) return dir;
            dir = dir.getParent();
        }
        throw new IllegalStateException("could not locate DORA provider register vector");
    }
}
