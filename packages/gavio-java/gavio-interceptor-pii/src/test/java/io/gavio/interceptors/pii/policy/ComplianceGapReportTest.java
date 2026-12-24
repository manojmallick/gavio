package io.gavio.interceptors.pii.policy;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import io.gavio.json.Json;
import io.gavio.platform.PlatformRuntime;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.stream.Collectors;
import org.junit.jupiter.api.Test;

class ComplianceGapReportTest {

    private static Path rootPath() {
        Path dir = Path.of("").toAbsolutePath();
        while (dir != null) {
            if (Files.isRegularFile(dir.resolve("test-vectors/compliance/gap-report.json"))) return dir;
            dir = dir.getParent();
        }
        throw new IllegalStateException("could not locate compliance gap report vector");
    }

    private static Map<String, Object> read(String relativePath) throws IOException {
        return Json.parseObject(Files.readString(rootPath().resolve(relativePath)));
    }

    @Test
    void verifiesSharedVectorAndCanonicalDigest() throws IOException {
        Map<String, Object> report = read("test-vectors/compliance/gap-report.json");
        @SuppressWarnings("unchecked")
        Map<String, Object> integrity = (Map<String, Object>) report.get("integrity");
        assertTrue(ComplianceGapReport.verify(report));
        assertEquals(integrity.get("value"), ComplianceGapReport.digest(report));
    }

    @Test
    void buildsSamePerArticleReportAsSharedVector() throws IOException {
        Map<String, Object> expected = read("test-vectors/compliance/gap-report.json");
        @SuppressWarnings("unchecked")
        Map<String, Object> catalogue = (Map<String, Object>) expected.get("catalogue");
        @SuppressWarnings("unchecked")
        Map<String, Object> profile = (Map<String, Object>) expected.get("sourceProfile");
        Map<String, Object> actual = ComplianceGapReport.build(
                expected.get("generatedAt").toString(), catalogue, profile);

        assertTrue(ComplianceGapReport.verify(actual));
        assertEquals(expected, actual);
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> articles = (List<Map<String, Object>>) actual.get("articles");
        assertEquals(10, articles.size());
        Set<String> frameworks = articles.stream()
                .map(article -> article.get("framework").toString())
                .collect(Collectors.toSet());
        assertEquals(Set.of("DORA", "GDPR", "EU_AI_ACT", "NIS2"), frameworks);
        assertFalse(actual.containsKey("score"));
        assertFalse(actual.containsKey("complianceScore"));
        assertTrue(articles.stream().anyMatch(article -> !((List<?>) article.get("externalEvidenceRequired")).isEmpty()));
    }

    @Test
    void rejectsTamperedRowsSourcesDigestsAndDuplicateControls() throws IOException {
        Map<String, Object> changed = copy(read("test-vectors/compliance/gap-report.json"));
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> articles = (List<Map<String, Object>>) changed.get("articles");
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> artifacts = (List<Map<String, Object>>) articles.get(0).get("evidenceArtifacts");
        artifacts.get(0).put("status", "not_reported");
        assertFalse(ComplianceGapReport.verify(changed));

        changed = copy(read("test-vectors/compliance/gap-report.json"));
        @SuppressWarnings("unchecked")
        Map<String, Object> integrity = (Map<String, Object>) changed.get("integrity");
        integrity.put("value", "0".repeat(64));
        assertFalse(ComplianceGapReport.verify(changed));

        changed = copy(read("test-vectors/compliance/gap-report.json"));
        @SuppressWarnings("unchecked")
        Map<String, Object> changedCatalogue = (Map<String, Object>) changed.get("catalogue");
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> mappings = (List<Map<String, Object>>) changedCatalogue.get("controls");
        mappings.get(0).put("controlDescription", mappings.get(0).get("controlDescription") + " Tampered.");
        assertFalse(ComplianceGapReport.verify(changed));

        changed = copy(read("test-vectors/compliance/gap-report.json"));
        @SuppressWarnings("unchecked")
        Map<String, Object> changedProfile = (Map<String, Object>) changed.get("sourceProfile");
        changedProfile.put("profileId", "tampered-profile");
        assertFalse(ComplianceGapReport.verify(changed));

        Map<String, Object> vector = read("test-vectors/compliance/gap-report.json");
        @SuppressWarnings("unchecked")
        Map<String, Object> catalogue = (Map<String, Object>) vector.get("catalogue");
        @SuppressWarnings("unchecked")
        Map<String, Object> profile = copy((Map<String, Object>) vector.get("sourceProfile"));
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> controls = (List<Map<String, Object>>) profile.get("controls");
        controls.add(copy(controls.get(0)));
        profile.put("readiness", PlatformRuntime.readiness(profile));
        profile.put("profileHash", PlatformRuntime.hashProfile(profile));
        Map<String, Object> duplicateProfile = profile;
        assertThrows(IllegalArgumentException.class, () -> ComplianceGapReport.build(
                vector.get("generatedAt").toString(), catalogue, duplicateProfile));

        profile = copy((Map<String, Object>) vector.get("sourceProfile"));
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> invalidControls = (List<Map<String, Object>>) profile.get("controls");
        invalidControls.get(0).put("type", "unknown");
        profile.put("readiness", PlatformRuntime.readiness(profile));
        profile.put("profileHash", PlatformRuntime.hashProfile(profile));
        Map<String, Object> invalidProfile = profile;
        assertThrows(IllegalArgumentException.class, () -> ComplianceGapReport.build(
                vector.get("generatedAt").toString(), catalogue, invalidProfile));
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> copy(Map<String, Object> value) {
        return (Map<String, Object>) copyValue(value);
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
