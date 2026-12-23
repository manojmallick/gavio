package io.gavio.interceptors.pii.policy;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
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

class ComplianceCatalogueVerifierTest {

    private static Path vectorPath() {
        Path dir = Path.of("").toAbsolutePath();
        while (dir != null) {
            Path candidate = dir.resolve("test-vectors/compliance/control-catalogue.json");
            if (Files.isRegularFile(candidate)) return candidate;
            dir = dir.getParent();
        }
        throw new IllegalStateException("could not locate compliance catalogue vector");
    }

    private static Map<String, Object> vector() throws IOException {
        return Json.parseObject(Files.readString(vectorPath()));
    }

    @Test
    void verifiesSharedCatalogueVectorAndDigest() throws IOException {
        Map<String, Object> catalogue = vector();
        @SuppressWarnings("unchecked")
        Map<String, Object> integrity = (Map<String, Object>) catalogue.get("integrity");
        assertTrue(ComplianceCatalogueVerifier.verify(catalogue));
        assertEquals(integrity.get("value"), ComplianceCatalogueVerifier.digest(catalogue));
    }

    @Test
    void rejectsTamperingAndInvalidShape() throws IOException {
        Map<String, Object> changed = copy(vector());
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> controls = (List<Map<String, Object>>) changed.get("controls");
        controls.get(0).put("controlDescription", controls.get(0).get("controlDescription") + " Tampered.");
        assertFalse(ComplianceCatalogueVerifier.verify(changed));

        Map<String, Object> incomplete = copy(vector());
        @SuppressWarnings("unchecked")
        List<Object> incompleteControls = (List<Object>) incomplete.get("controls");
        incompleteControls.remove(incompleteControls.size() - 1);
        assertFalse(ComplianceCatalogueVerifier.verify(incomplete));

        Map<String, Object> unknownField = copy(vector());
        unknownField.put("unexpected", true);
        assertFalse(ComplianceCatalogueVerifier.verify(unknownField));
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
