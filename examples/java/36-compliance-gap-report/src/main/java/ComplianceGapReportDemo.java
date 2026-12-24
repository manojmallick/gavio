import io.gavio.interceptors.pii.policy.ComplianceGapReport;
import io.gavio.json.Json;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;

public final class ComplianceGapReportDemo {

    private ComplianceGapReportDemo() {}

    public static void main(String[] args) throws Exception {
        Path root = findRoot();
        Map<String, Object> vector = Json.parseObject(
                Files.readString(root.resolve("test-vectors/compliance/gap-report.json")));
        @SuppressWarnings("unchecked")
        Map<String, Object> catalogue = (Map<String, Object>) vector.get("catalogue");
        @SuppressWarnings("unchecked")
        Map<String, Object> profile = (Map<String, Object>) vector.get("sourceProfile");
        Map<String, Object> report = ComplianceGapReport.build(
                vector.get("generatedAt").toString(), catalogue, profile);

        if (!ComplianceGapReport.verify(report)) {
            throw new IllegalStateException("compliance gap report verification failed");
        }
        if (!report.equals(vector)) {
            throw new IllegalStateException("generated report differs from the shared cross-SDK vector");
        }
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> articles = (List<Map<String, Object>>) report.get("articles");
        int gapCount = articles.stream()
                .mapToInt(article -> ((List<?>) article.get("gaps")).size())
                .sum();
        @SuppressWarnings("unchecked")
        Map<String, Object> integrity = (Map<String, Object>) report.get("integrity");
        System.out.println("verified articles: " + articles.size());
        System.out.println("per-artifact gaps: " + gapCount);
        System.out.println("integrity: sha256:" + integrity.get("value"));
    }

    private static Path findRoot() {
        Path dir = Path.of("").toAbsolutePath();
        while (dir != null) {
            if (Files.isRegularFile(dir.resolve("test-vectors/compliance/gap-report.json"))) return dir;
            dir = dir.getParent();
        }
        throw new IllegalStateException("could not locate compliance gap report vector");
    }
}
