package io.gavio.interceptors.pii.policy;

import io.gavio.json.Json;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;
import java.util.regex.Pattern;

/** Structural and deterministic integrity verification for F-COMP-01 catalogues. */
public final class ComplianceCatalogueVerifier {

    public static final String SCHEMA_VERSION = "1.0.0";
    private static final Pattern SEMVER = Pattern.compile("[0-9]+\\.[0-9]+\\.[0-9]+");
    private static final Pattern DIGEST = Pattern.compile("[0-9a-f]{64}");
    private static final Map<String, Framework> FRAMEWORKS = Map.of(
            "DORA", new Framework(
                    "Regulation (EU) 2022/2554",
                    "https://eur-lex.europa.eu/eli/reg/2022/2554/oj/eng",
                    Set.of("28", "29", "30")),
            "GDPR", new Framework(
                    "Regulation (EU) 2016/679",
                    "https://eur-lex.europa.eu/eli/reg/2016/679/oj/eng",
                    Set.of("5", "25", "30", "32")),
            "EU_AI_ACT", new Framework(
                    "Regulation (EU) 2024/1689",
                    "https://eur-lex.europa.eu/eli/reg/2024/1689/oj/eng",
                    Set.of("12", "13")),
            "NIS2", new Framework(
                    "Directive (EU) 2022/2555",
                    "https://eur-lex.europa.eu/eli/dir/2022/2555/oj/eng",
                    Set.of("21")));
    private static final Set<String> ROOT_KEYS = Set.of(
            "$schema", "schemaVersion", "catalogueId", "version", "title", "description",
            "applicabilityNotice", "controls", "integrity");
    private static final Set<String> CONTROL_KEYS = Set.of(
            "id", "framework", "legalReference", "applicability", "controlDescription",
            "evidenceArtifacts", "limitations", "externalEvidenceRequired");
    private static final Set<String> EXPECTED_IDS = expectedIds();

    private ComplianceCatalogueVerifier() {
    }

    /** Return the lowercase SHA-256 digest after replacing integrity.value with JSON null. */
    public static String digest(Map<String, Object> catalogue) {
        if (!valid(catalogue, true)) {
            throw new IllegalArgumentException("invalid compliance catalogue structure");
        }
        @SuppressWarnings("unchecked")
        Map<String, Object> payload = (Map<String, Object>) copy(catalogue);
        @SuppressWarnings("unchecked")
        Map<String, Object> integrity = (Map<String, Object>) payload.get("integrity");
        integrity.put("value", null);
        byte[] bytes = Json.write(canonicalize(payload)).getBytes(StandardCharsets.UTF_8);
        try {
            byte[] hash = MessageDigest.getInstance("SHA-256").digest(bytes);
            StringBuilder out = new StringBuilder(hash.length * 2);
            for (byte item : hash) out.append(String.format("%02x", item & 0xff));
            return out.toString();
        } catch (NoSuchAlgorithmException ex) {
            throw new IllegalStateException("SHA-256 is unavailable", ex);
        }
    }

    /** Return true only for the complete supported catalogue shape and matching digest. */
    public static boolean verify(Map<String, Object> catalogue) {
        if (!valid(catalogue, false)) return false;
        Object rawIntegrity = catalogue.get("integrity");
        if (!(rawIntegrity instanceof Map<?, ?> integrity)) return false;
        try {
            return digest(catalogue).equals(integrity.get("value"));
        } catch (IllegalArgumentException ex) {
            return false;
        }
    }

    private static boolean valid(Map<String, Object> value, boolean allowEmptyDigest) {
        if (value == null || !value.keySet().equals(ROOT_KEYS)) return false;
        if (!"https://gavio.io/schema/ComplianceControlCatalogue.v1.json".equals(value.get("$schema"))
                || !SCHEMA_VERSION.equals(value.get("schemaVersion"))
                || !"gavio.eu-compliance-controls".equals(value.get("catalogueId"))
                || !nonEmpty(value.get("version"))
                || !SEMVER.matcher(value.get("version").toString()).matches()
                || !nonEmpty(value.get("title"))
                || !nonEmpty(value.get("description"))
                || !nonEmpty(value.get("applicabilityNotice"))) return false;

        Object rawControls = value.get("controls");
        if (!(rawControls instanceof List<?> controls) || controls.size() != EXPECTED_IDS.size()) return false;
        Set<String> seen = new java.util.HashSet<>();
        for (Object rawControl : controls) {
            if (!(rawControl instanceof Map<?, ?> control) || !control.keySet().equals(CONTROL_KEYS)) return false;
            Object rawId = control.get("id");
            if (!nonEmpty(rawId) || !seen.add(rawId.toString())) return false;
            Object rawFramework = control.get("framework");
            if (!(rawFramework instanceof String framework) || !FRAMEWORKS.containsKey(framework)) return false;
            Framework details = FRAMEWORKS.get(framework);
            Object rawReference = control.get("legalReference");
            if (!(rawReference instanceof Map<?, ?> reference)
                    || !reference.keySet().equals(Set.of("instrument", "article", "sourceUrl"))) return false;
            Object rawArticle = reference.get("article");
            if (!(rawArticle instanceof String article)
                    || !details.articles().contains(article)
                    || !rawId.equals(framework + "-" + article)
                    || !details.instrument().equals(reference.get("instrument"))
                    || !details.sourceUrl().equals(reference.get("sourceUrl"))) return false;
            if (!nonEmpty(control.get("applicability")) || !nonEmpty(control.get("controlDescription"))) return false;
            Object rawArtifacts = control.get("evidenceArtifacts");
            if (!(rawArtifacts instanceof List<?> artifacts) || artifacts.isEmpty()) return false;
            for (Object rawArtifact : artifacts) {
                if (!(rawArtifact instanceof Map<?, ?> artifact)
                        || !artifact.keySet().equals(Set.of("id", "kind", "description"))
                        || !nonEmpty(artifact.get("id"))
                        || !("gavio".equals(artifact.get("kind")) || "external".equals(artifact.get("kind")))
                        || !nonEmpty(artifact.get("description"))) return false;
            }
            if (!stringList(control.get("limitations"), 1)
                    || !stringList(control.get("externalEvidenceRequired"), 0)) return false;
        }
        if (!seen.equals(EXPECTED_IDS)) return false;

        Object rawIntegrity = value.get("integrity");
        if (!(rawIntegrity instanceof Map<?, ?> integrity)
                || !integrity.keySet().equals(Set.of("algorithm", "value"))
                || !"sha256".equals(integrity.get("algorithm"))) return false;
        Object digest = integrity.get("value");
        return digest == null && allowEmptyDigest
                || digest instanceof String text && DIGEST.matcher(text).matches();
    }

    private static boolean nonEmpty(Object value) {
        return value instanceof String text && !text.isBlank();
    }

    private static boolean stringList(Object value, int minimum) {
        if (!(value instanceof List<?> list) || list.size() < minimum) return false;
        return list.stream().allMatch(ComplianceCatalogueVerifier::nonEmpty);
    }

    private static Set<String> expectedIds() {
        java.util.HashSet<String> ids = new java.util.HashSet<>();
        FRAMEWORKS.forEach((name, framework) -> framework.articles().forEach(article -> ids.add(name + "-" + article)));
        return Set.copyOf(ids);
    }

    private static Object copy(Object value) {
        if (value instanceof Map<?, ?> map) {
            Map<String, Object> out = new LinkedHashMap<>();
            map.forEach((key, item) -> out.put(key.toString(), copy(item)));
            return out;
        }
        if (value instanceof List<?> list) {
            List<Object> out = new ArrayList<>();
            list.forEach(item -> out.add(copy(item)));
            return out;
        }
        return value;
    }

    private static Object canonicalize(Object value) {
        if (value instanceof Map<?, ?> map) {
            Map<String, Object> out = new TreeMap<>();
            map.forEach((key, item) -> out.put(key.toString(), canonicalize(item)));
            return out;
        }
        if (value instanceof List<?> list) return list.stream().map(ComplianceCatalogueVerifier::canonicalize).toList();
        return value;
    }

    private record Framework(String instrument, String sourceUrl, Set<String> articles) {
    }
}
