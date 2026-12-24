package io.gavio.interceptors.pii.policy;

import io.gavio.json.CanonicalJson;
import io.gavio.trust.ProductionTrust;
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

/** Builds and verifies a per-framework, per-period F-COMP-02 evidence index. */
public final class ComplianceEvidenceExport {

    public static final String SCHEMA_VERSION = "1.0.0";
    public static final String ASSURANCE_NOTICE =
            "Evidence index only; not legal advice or a compliance determination.";
    public static final String SCHEMA_URI = "https://gavio.io/schema/ComplianceEvidenceExport.v1.json";
    private static final Pattern UTC_TIMESTAMP = Pattern.compile(
            "[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\\.[0-9]{1,3})?Z");
    private static final Pattern DIGEST = Pattern.compile("[0-9a-f]{64}");
    private static final Set<String> FRAMEWORKS = Set.of("DORA", "GDPR", "EU_AI_ACT", "NIS2");
    private static final Set<String> ROOT_KEYS = Set.of(
            "$schema", "schemaVersion", "assuranceNotice", "framework", "periodStart", "periodEnd",
            "generatedAt", "catalogue", "sourceTrustBundle", "controls", "integrity");

    private ComplianceEvidenceExport() {
    }

    /** Build the export after verifying both complete source documents. */
    public static Map<String, Object> build(
            String framework,
            String periodStart,
            String periodEnd,
            String generatedAt,
            Map<String, Object> catalogue,
            Map<String, Object> sourceTrustBundle) {
        if (framework == null || !FRAMEWORKS.contains(framework)) {
            throw new IllegalArgumentException("unsupported compliance framework: " + framework);
        }
        if (!ComplianceCatalogueVerifier.verify(catalogue)) {
            throw new IllegalArgumentException("compliance catalogue failed verification");
        }
        if (!ProductionTrust.verify(sourceTrustBundle).valid()) {
            throw new IllegalArgumentException("source Trust Bundle failed verification");
        }
        if (!validTimestamp(generatedAt)) {
            throw new IllegalArgumentException("generatedAt must be an ISO 8601 UTC timestamp ending in Z");
        }
        Map<?, ?> sourcePeriod = residencyPeriod(sourceTrustBundle);
        if (!validTimestamp(periodStart) || !validTimestamp(periodEnd)
                || !isBefore(periodStart, periodEnd)
                || !periodStart.equals(sourcePeriod.get("periodStart"))
                || !periodEnd.equals(sourcePeriod.get("periodEnd"))) {
            throw new IllegalArgumentException(
                    "requested period must exactly match source Trust Bundle residencyPeriod");
        }

        @SuppressWarnings("unchecked")
        Map<String, Object> catalogueCopy = (Map<String, Object>) copy(catalogue);
        @SuppressWarnings("unchecked")
        Map<String, Object> trustBundleCopy = (Map<String, Object>) copy(sourceTrustBundle);
        List<Object> controls = controlsFor(catalogueCopy, framework);
        if (controls.isEmpty()) {
            throw new IllegalArgumentException("catalogue has no controls for framework: " + framework);
        }

        Map<String, Object> result = new LinkedHashMap<>();
        result.put("$schema", SCHEMA_URI);
        result.put("schemaVersion", SCHEMA_VERSION);
        result.put("assuranceNotice", ASSURANCE_NOTICE);
        result.put("framework", framework);
        result.put("periodStart", periodStart);
        result.put("periodEnd", periodEnd);
        result.put("generatedAt", generatedAt);
        result.put("catalogue", catalogueCopy);
        result.put("sourceTrustBundle", trustBundleCopy);
        result.put("controls", controls);
        Map<String, Object> integrity = new LinkedHashMap<>();
        integrity.put("algorithm", "sha256");
        integrity.put("value", null);
        result.put("integrity", integrity);
        @SuppressWarnings("unchecked")
        Map<String, Object> resultIntegrity = (Map<String, Object>) result.get("integrity");
        resultIntegrity.put("value", digest(result));
        return result;
    }

    /** Return the lowercase SHA-256 digest after setting integrity.value to JSON null. */
    public static String digest(Map<String, Object> export) {
        if (!validShape(export, true)) {
            throw new IllegalArgumentException("invalid compliance evidence export structure");
        }
        @SuppressWarnings("unchecked")
        Map<String, Object> payload = (Map<String, Object>) copy(export);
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

    /** Verify the envelope, source documents, exact framework subset and export digest. */
    public static boolean verify(Map<String, Object> export) {
        if (!validShape(export, false)) return false;
        try {
            @SuppressWarnings("unchecked")
            Map<String, Object> catalogue = (Map<String, Object>) export.get("catalogue");
            @SuppressWarnings("unchecked")
            Map<String, Object> sourceTrustBundle = (Map<String, Object>) export.get("sourceTrustBundle");
            if (!ComplianceCatalogueVerifier.verify(catalogue)
                    || !ProductionTrust.verify(sourceTrustBundle).valid()) return false;
            Map<?, ?> sourcePeriod = residencyPeriod(sourceTrustBundle);
            if (!export.get("periodStart").equals(sourcePeriod.get("periodStart"))
                    || !export.get("periodEnd").equals(sourcePeriod.get("periodEnd"))) return false;
            List<Object> expected = controlsFor(catalogue, export.get("framework").toString());
            if (expected.isEmpty() || !expected.equals(export.get("controls"))) return false;
            @SuppressWarnings("unchecked")
            Map<String, Object> integrity = (Map<String, Object>) export.get("integrity");
            return digest(export).equals(integrity.get("value"));
        } catch (RuntimeException error) {
            return false;
        }
    }

    private static boolean validShape(Map<String, Object> value, boolean allowEmptyDigest) {
        if (value == null || !value.keySet().equals(ROOT_KEYS)
                || !SCHEMA_URI.equals(value.get("$schema"))
                || !SCHEMA_VERSION.equals(value.get("schemaVersion"))
                || !ASSURANCE_NOTICE.equals(value.get("assuranceNotice"))
                || !(value.get("framework") instanceof String framework) || !FRAMEWORKS.contains(framework)
                || !validTimestamp(value.get("periodStart")) || !validTimestamp(value.get("periodEnd"))
                || !isBefore(value.get("periodStart").toString(), value.get("periodEnd").toString())
                || !validTimestamp(value.get("generatedAt"))
                || !(value.get("catalogue") instanceof Map<?, ?>)
                || !(value.get("sourceTrustBundle") instanceof Map<?, ?>)
                || !(value.get("controls") instanceof List<?> controls) || controls.isEmpty()
                || !(value.get("integrity") instanceof Map<?, ?> integrity)
                || !integrity.keySet().equals(Set.of("algorithm", "value"))
                || !"sha256".equals(integrity.get("algorithm"))) return false;
        Object rawDigest = integrity.get("value");
        return rawDigest == null && allowEmptyDigest
                || rawDigest instanceof String text && DIGEST.matcher(text).matches();
    }

    private static Map<?, ?> residencyPeriod(Map<String, Object> bundle) {
        Object evidenceValue = bundle.get("evidence");
        if (!(evidenceValue instanceof Map<?, ?> evidence)
                || !(evidence.get("residencyPeriod") instanceof Map<?, ?> period)) {
            throw new IllegalArgumentException("source Trust Bundle is missing residencyPeriod evidence");
        }
        return period;
    }

    private static List<Object> controlsFor(Map<String, Object> catalogue, String framework) {
        Object rawControls = catalogue.get("controls");
        if (!(rawControls instanceof List<?> controls)) return List.of();
        List<Object> selected = new ArrayList<>();
        for (Object rawControl : controls) {
            if (rawControl instanceof Map<?, ?> control && framework.equals(control.get("framework"))) {
                selected.add(rawControl);
            }
        }
        return selected;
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

    private static boolean isBefore(String start, String end) {
        try {
            return Instant.parse(start).isBefore(Instant.parse(end));
        } catch (DateTimeParseException error) {
            return false;
        }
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
