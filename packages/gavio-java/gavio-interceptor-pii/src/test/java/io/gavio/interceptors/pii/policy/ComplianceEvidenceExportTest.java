package io.gavio.interceptors.pii.policy;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import io.gavio.json.Json;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;

class ComplianceEvidenceExportTest {

    private static Path rootPath() {
        Path dir = Path.of("").toAbsolutePath();
        while (dir != null) {
            if (Files.isRegularFile(dir.resolve("test-vectors/compliance/evidence-export.json"))) return dir;
            dir = dir.getParent();
        }
        throw new IllegalStateException("could not locate compliance evidence export vector");
    }

    private static Map<String, Object> read(String relativePath) throws IOException {
        return Json.parseObject(Files.readString(rootPath().resolve(relativePath)));
    }

    @Test
    void verifiesSharedExportVectorAndDigest() throws IOException {
        Map<String, Object> export = read("test-vectors/compliance/evidence-export.json");
        @SuppressWarnings("unchecked")
        Map<String, Object> integrity = (Map<String, Object>) export.get("integrity");
        assertTrue(ComplianceEvidenceExport.verify(export));
        assertEquals(integrity.get("value"), ComplianceEvidenceExport.digest(export));
    }

    @Test
    void buildsSameFrameworkPeriodBundleAsSharedVector() throws IOException {
        Map<String, Object> catalogue = read("test-vectors/compliance/control-catalogue.json");
        Map<String, Object> sourceTrustBundle = read("test-vectors/trust/residency-period-report.json");
        Map<String, Object> expected = read("test-vectors/compliance/evidence-export.json");
        @SuppressWarnings("unchecked")
        Map<String, Object> evidence = (Map<String, Object>) sourceTrustBundle.get("evidence");
        @SuppressWarnings("unchecked")
        Map<String, Object> period = (Map<String, Object>) evidence.get("residencyPeriod");

        Map<String, Object> actual = ComplianceEvidenceExport.build(
                "GDPR",
                period.get("periodStart").toString(),
                period.get("periodEnd").toString(),
                "2026-07-13T00:00:00Z",
                catalogue,
                sourceTrustBundle);
        assertTrue(ComplianceEvidenceExport.verify(actual));
        assertEquals(expected.get("integrity"), actual.get("integrity"));
        assertEquals(expected.get("controls"), actual.get("controls"));
    }

    @Test
    void rejectsTamperingAndMismatchedPeriods() throws IOException {
        Map<String, Object> changed = copy(read("test-vectors/compliance/evidence-export.json"));
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> controls = (List<Map<String, Object>>) changed.get("controls");
        controls.get(0).put("controlDescription", controls.get(0).get("controlDescription") + " Tampered.");
        assertFalse(ComplianceEvidenceExport.verify(changed));

        changed = copy(read("test-vectors/compliance/evidence-export.json"));
        changed.put("framework", "DORA");
        assertFalse(ComplianceEvidenceExport.verify(changed));

        Map<String, Object> catalogue = read("test-vectors/compliance/control-catalogue.json");
        Map<String, Object> sourceTrustBundle = read("test-vectors/trust/residency-period-report.json");
        assertThrows(IllegalArgumentException.class, () -> ComplianceEvidenceExport.build(
                "GDPR", "2026-07-12T00:00:00Z", "2026-07-14T00:00:00Z",
                "2026-07-13T00:00:00Z", catalogue, sourceTrustBundle));
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> copy(Map<String, Object> value) {
        Map<String, Object> out = new LinkedHashMap<>();
        value.forEach((key, item) -> out.put(key, copyValue(item)));
        return out;
    }

    private static Object copyValue(Object value) {
        if (value instanceof Map<?, ?> map) {
            Map<String, Object> out = new LinkedHashMap<>();
            map.forEach((key, item) -> out.put(key.toString(), copyValue(item)));
            return out;
        }
        if (value instanceof List<?> list) {
            List<Object> out = new ArrayList<>();
            list.forEach(item -> out.add(copyValue(item)));
            return out;
        }
        return value;
    }
}
