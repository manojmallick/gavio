import io.gavio.interceptors.pii.policy.ComplianceEvidenceExport;
import io.gavio.json.Json;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Map;

public final class ComplianceEvidenceExportDemo {

    private ComplianceEvidenceExportDemo() {
    }

    public static void main(String[] args) throws Exception {
        Path root = findRoot();
        Map<String, Object> catalogue = read(root, "test-vectors/compliance/control-catalogue.json");
        Map<String, Object> sourceTrustBundle = read(root, "test-vectors/trust/residency-period-report.json");
        Map<String, Object> vector = read(root, "test-vectors/compliance/evidence-export.json");
        @SuppressWarnings("unchecked")
        Map<String, Object> evidence = (Map<String, Object>) sourceTrustBundle.get("evidence");
        @SuppressWarnings("unchecked")
        Map<String, Object> period = (Map<String, Object>) evidence.get("residencyPeriod");

        Map<String, Object> export = ComplianceEvidenceExport.build(
                "GDPR",
                period.get("periodStart").toString(),
                period.get("periodEnd").toString(),
                "2026-07-13T00:00:00Z",
                catalogue,
                sourceTrustBundle);
        if (!ComplianceEvidenceExport.verify(export)) {
            throw new IllegalStateException("compliance evidence export verification failed");
        }
        @SuppressWarnings("unchecked")
        Map<String, Object> actualIntegrity = (Map<String, Object>) export.get("integrity");
        @SuppressWarnings("unchecked")
        Map<String, Object> vectorIntegrity = (Map<String, Object>) vector.get("integrity");
        if (!actualIntegrity.get("value").equals(vectorIntegrity.get("value"))) {
            throw new IllegalStateException("generated export differs from the shared cross-SDK vector");
        }
        @SuppressWarnings("unchecked")
        java.util.List<Object> controls = (java.util.List<Object>) export.get("controls");
        System.out.println("verified GDPR " + export.get("periodStart") + "/" + export.get("periodEnd"));
        System.out.println("controls: " + controls.size());
        System.out.println("integrity: sha256:" + actualIntegrity.get("value"));
    }

    private static Path findRoot() {
        Path dir = Path.of("").toAbsolutePath();
        while (dir != null) {
            if (Files.isRegularFile(dir.resolve("test-vectors/compliance/evidence-export.json"))) return dir;
            dir = dir.getParent();
        }
        throw new IllegalStateException("could not locate compliance evidence export vector");
    }

    private static Map<String, Object> read(Path root, String relative) throws Exception {
        return Json.parseObject(Files.readString(root.resolve(relative)));
    }
}
