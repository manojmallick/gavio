import io.gavio.interceptors.pii.policy.ComplianceCatalogueVerifier;
import io.gavio.json.Json;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Map;

public final class ComplianceCatalogueDemo {

    private ComplianceCatalogueDemo() {
    }

    public static void main(String[] args) throws Exception {
        Path dir = Path.of("").toAbsolutePath();
        Path vector = null;
        while (dir != null) {
            Path candidate = dir.resolve("test-vectors/compliance/control-catalogue.json");
            if (Files.isRegularFile(candidate)) {
                vector = candidate;
                break;
            }
            dir = dir.getParent();
        }
        if (vector == null) throw new IllegalStateException("could not locate compliance catalogue vector");
        Map<String, Object> catalogue = Json.parseObject(Files.readString(vector));
        if (!ComplianceCatalogueVerifier.verify(catalogue)) {
            throw new IllegalStateException("EU compliance catalogue verification failed");
        }
        @SuppressWarnings("unchecked")
        Map<String, Object> integrity = (Map<String, Object>) catalogue.get("integrity");
        @SuppressWarnings("unchecked")
        java.util.List<Object> controls = (java.util.List<Object>) catalogue.get("controls");
        System.out.println("verified " + catalogue.get("catalogueId") + " " + catalogue.get("version"));
        System.out.println("mappings: " + controls.size());
        System.out.println("integrity: sha256:" + integrity.get("value"));
    }
}
