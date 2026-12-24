package io.gavio.interceptors.pii.policy;

import io.gavio.json.CanonicalJson;
import io.gavio.platform.PlatformRuntime;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.Instant;
import java.time.format.DateTimeParseException;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.regex.Pattern;

/** Builds and verifies a per-article compliance evidence gap report. */
public final class ComplianceGapReport {

    public static final String SCHEMA_VERSION = "1.0.0";
    public static final String SCHEMA_URI = "https://gavio.io/schema/ComplianceGapReport.v1.json";
    public static final String ASSURANCE_NOTICE =
            "Statuses reflect profile-reported evidence only; this report is not legal advice "
                    + "or a compliance determination.";
    private static final Pattern UTC_TIMESTAMP = Pattern.compile(
            "[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\\.[0-9]{1,3})?Z");
    private static final Pattern DIGEST = Pattern.compile("[0-9a-f]{64}");
    private static final Set<String> PROFILE_STATUSES = Set.of("pass", "warn", "fail", "not_applicable");
    private static final Set<String> PROFILE_CONTROL_TYPES = Set.of(
            "policy_pack", "budget_policy", "tool_runtime", "eval_suite",
            "trust_bundle", "release_gate", "integration", "other");
    private static final Set<String> GAP_STATUSES = Set.of("warn", "fail", "not_reported");
    private static final Set<String> ROOT_KEYS = Set.of(
            "$schema", "schemaVersion", "assuranceNotice", "generatedAt", "catalogue", "sourceProfile",
            "articles", "integrity");

    private ComplianceGapReport() {
    }

    /** Build the report from a verified catalogue and Platform Runtime Profile. */
    public static Map<String, Object> build(
            String generatedAt,
            Map<String, Object> catalogue,
            Map<String, Object> profile) {
        if (!ComplianceCatalogueVerifier.verify(catalogue)) {
            throw new IllegalArgumentException("compliance catalogue failed verification");
        }
        try {
            if (!PlatformRuntime.verify(profile).valid()) {
                throw new IllegalArgumentException("Platform Runtime Profile failed verification");
            }
        } catch (RuntimeException error) {
            if ("Platform Runtime Profile failed verification".equals(error.getMessage())) throw error;
            throw new IllegalArgumentException("Platform Runtime Profile is malformed", error);
        }
        if (!validTimestamp(generatedAt)) {
            throw new IllegalArgumentException("generatedAt must be an ISO 8601 UTC timestamp ending in Z");
        }
        Map<String, Map<String, Object>> profileControls = profileControlIndex(profile);
        @SuppressWarnings("unchecked")
        Map<String, Object> catalogueCopy = (Map<String, Object>) copy(catalogue);
        @SuppressWarnings("unchecked")
        Map<String, Object> profileCopy = (Map<String, Object>) copy(profile);
        List<Map<String, Object>> articles = new ArrayList<>();
        for (Map<String, Object> control : mapList(catalogueCopy.get("controls"))) {
            articles.add(articleReport(control, profileControls));
        }

        Map<String, Object> result = new LinkedHashMap<>();
        result.put("$schema", SCHEMA_URI);
        result.put("schemaVersion", SCHEMA_VERSION);
        result.put("assuranceNotice", ASSURANCE_NOTICE);
        result.put("generatedAt", generatedAt);
        result.put("catalogue", catalogueCopy);
        result.put("sourceProfile", profileCopy);
        result.put("articles", articles);
        Map<String, Object> integrity = new LinkedHashMap<>();
        integrity.put("algorithm", "sha256");
        integrity.put("value", null);
        result.put("integrity", integrity);
        integrity.put("value", digest(result));
        return result;
    }

    /** Return the lowercase digest after replacing integrity.value with JSON null. */
    public static String digest(Map<String, Object> report) {
        if (!validShape(report, true)) {
            throw new IllegalArgumentException("invalid compliance gap report structure");
        }
        @SuppressWarnings("unchecked")
        Map<String, Object> payload = (Map<String, Object>) copy(report);
        @SuppressWarnings("unchecked")
        Map<String, Object> integrity = (Map<String, Object>) payload.get("integrity");
        integrity.put("value", null);
        try {
            byte[] hash = MessageDigest.getInstance("SHA-256")
                    .digest(CanonicalJson.write(payload).getBytes(StandardCharsets.UTF_8));
            StringBuilder out = new StringBuilder(hash.length * 2);
            for (byte item : hash) out.append(String.format("%02x", item & 0xff));
            return out.toString();
        } catch (NoSuchAlgorithmException error) {
            throw new IllegalStateException("SHA-256 is unavailable", error);
        }
    }

    /** Verify both source documents, the derived article rows, and the report digest. */
    public static boolean verify(Map<String, Object> report) {
        if (!validShape(report, false)) return false;
        try {
            @SuppressWarnings("unchecked")
            Map<String, Object> catalogue = (Map<String, Object>) report.get("catalogue");
            @SuppressWarnings("unchecked")
            Map<String, Object> profile = (Map<String, Object>) report.get("sourceProfile");
            if (!ComplianceCatalogueVerifier.verify(catalogue) || !PlatformRuntime.verify(profile).valid()) {
                return false;
            }
            Map<String, Map<String, Object>> profileControls = profileControlIndex(profile);
            List<Map<String, Object>> expected = new ArrayList<>();
            for (Map<String, Object> control : mapList(catalogue.get("controls"))) {
                expected.add(articleReport(control, profileControls));
            }
            if (!expected.equals(report.get("articles"))) return false;
            @SuppressWarnings("unchecked")
            Map<String, Object> integrity = (Map<String, Object>) report.get("integrity");
            return digest(report).equals(integrity.get("value"));
        } catch (RuntimeException error) {
            return false;
        }
    }

    private static Map<String, Object> articleReport(
            Map<String, Object> control,
            Map<String, Map<String, Object>> profileControls) {
        List<Map<String, Object>> artifacts = new ArrayList<>();
        List<Map<String, Object>> gaps = new ArrayList<>();
        for (Map<String, Object> artifact : mapList(control.get("evidenceArtifacts"))) {
            String artifactId = String.valueOf(artifact.get("id"));
            String kind = String.valueOf(artifact.get("kind"));
            Map<String, Object> reported = profileControls.get(artifactId);
            String status = reported == null ? "not_reported" : String.valueOf(reported.get("status"));
            Map<String, Object> detail = new LinkedHashMap<>();
            detail.put("id", artifact.get("id"));
            detail.put("kind", artifact.get("kind"));
            detail.put("description", artifact.get("description"));
            detail.put("status", status);
            if (reported != null && reported.get("source") instanceof String source) {
                detail.put("source", source);
            }
            artifacts.add(detail);
            if (GAP_STATUSES.contains(status)) {
                Map<String, Object> gap = new LinkedHashMap<>();
                gap.put("artifactId", artifact.get("id"));
                gap.put("kind", artifact.get("kind"));
                gap.put("status", status);
                gap.put("message", gapMessage(artifactId, status));
                gaps.add(gap);
            }
        }
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("id", control.get("id"));
        out.put("framework", control.get("framework"));
        out.put("legalReference", copy(control.get("legalReference")));
        out.put("applicability", control.get("applicability"));
        out.put("controlDescription", control.get("controlDescription"));
        out.put("evidenceArtifacts", artifacts);
        out.put("limitations", copy(control.get("limitations")));
        out.put("externalEvidenceRequired", copy(control.get("externalEvidenceRequired")));
        out.put("gaps", gaps);
        return out;
    }

    private static String gapMessage(String artifactId, String status) {
        return switch (status) {
            case "warn" -> "profile reports warning status for evidence artifact " + artifactId;
            case "fail" -> "profile reports failed status for evidence artifact " + artifactId;
            default -> "profile does not report evidence artifact " + artifactId;
        };
    }

    private static Map<String, Map<String, Object>> profileControlIndex(Map<String, Object> profile) {
        Object rawControls = profile.get("controls");
        if (!(rawControls instanceof List<?> controls)) {
            throw new IllegalArgumentException("Platform Runtime Profile controls must be an array");
        }
        Map<String, Map<String, Object>> index = new LinkedHashMap<>();
        for (Object rawControl : controls) {
            if (!(rawControl instanceof Map<?, ?> map)) {
                throw new IllegalArgumentException("Platform Runtime Profile controls must contain objects");
            }
            @SuppressWarnings("unchecked")
            Map<String, Object> control = (Map<String, Object>) map;
            Object rawId = control.get("id");
            Object type = control.get("type");
            Object status = control.get("status");
            if (!(rawId instanceof String id) || id.isBlank()) {
                throw new IllegalArgumentException("Platform Runtime Profile control IDs must be non-empty strings");
            }
            if (!(type instanceof String typeText) || !PROFILE_CONTROL_TYPES.contains(typeText)) {
                throw new IllegalArgumentException("unsupported Platform Runtime Profile control type for " + id);
            }
            if (!(status instanceof String statusText) || !PROFILE_STATUSES.contains(statusText)) {
                throw new IllegalArgumentException("unsupported Platform Runtime Profile control status for " + id);
            }
            if (index.containsKey(id)) {
                throw new IllegalArgumentException("duplicate Platform Runtime Profile control ID: " + id);
            }
            if (control.containsKey("source") && !(control.get("source") instanceof String)) {
                throw new IllegalArgumentException("Platform Runtime Profile control source must be a string: " + id);
            }
            index.put(id, control);
        }
        return index;
    }

    private static boolean validShape(Map<String, Object> value, boolean allowEmptyDigest) {
        if (value == null || !value.keySet().equals(ROOT_KEYS)
                || !SCHEMA_URI.equals(value.get("$schema"))
                || !SCHEMA_VERSION.equals(value.get("schemaVersion"))
                || !ASSURANCE_NOTICE.equals(value.get("assuranceNotice"))
                || !validTimestamp(value.get("generatedAt"))
                || !(value.get("catalogue") instanceof Map<?, ?>)
                || !(value.get("sourceProfile") instanceof Map<?, ?>)
                || !(value.get("articles") instanceof List<?>)) return false;
        Object rawIntegrity = value.get("integrity");
        if (!(rawIntegrity instanceof Map<?, ?> integrity)
                || !integrity.keySet().equals(Set.of("algorithm", "value"))
                || !"sha256".equals(integrity.get("algorithm"))) return false;
        Object rawDigest = integrity.get("value");
        return rawDigest == null && allowEmptyDigest
                || rawDigest instanceof String text && DIGEST.matcher(text).matches();
    }

    private static boolean validTimestamp(Object value) {
        if (!(value instanceof String text) || !UTC_TIMESTAMP.matcher(text).matches()) return false;
        try {
            Instant.parse(text);
            return true;
        } catch (DateTimeParseException error) {
            return false;
        }
    }

    private static List<Map<String, Object>> mapList(Object value) {
        if (!(value instanceof List<?> list)) return List.of();
        List<Map<String, Object>> out = new ArrayList<>();
        for (Object item : list) {
            if (item instanceof Map<?, ?> map) {
                @SuppressWarnings("unchecked")
                Map<String, Object> control = (Map<String, Object>) map;
                out.add(control);
            }
        }
        return out;
    }

    private static Object copy(Object value) {
        if (value instanceof Map<?, ?> map) {
            Map<String, Object> out = new LinkedHashMap<>();
            map.forEach((key, item) -> out.put(String.valueOf(key), copy(item)));
            return out;
        }
        if (value instanceof List<?> list) {
            List<Object> out = new ArrayList<>();
            list.forEach(item -> out.add(copy(item)));
            return out;
        }
        return value;
    }
}
