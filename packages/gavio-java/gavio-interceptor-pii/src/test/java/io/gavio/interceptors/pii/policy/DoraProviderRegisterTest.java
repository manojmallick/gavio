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

class DoraProviderRegisterTest {

    private static Path rootPath() {
        Path dir = Path.of("").toAbsolutePath();
        while (dir != null) {
            if (Files.isRegularFile(dir.resolve("test-vectors/compliance/provider-register.json"))) return dir;
            dir = dir.getParent();
        }
        throw new IllegalStateException("could not locate DORA provider register vector");
    }

    private static Map<String, Object> read(String relativePath) throws IOException {
        return Json.parseObject(Files.readString(rootPath().resolve(relativePath)));
    }

    private static List<Map<String, Object>> readEvents() throws IOException {
        List<Map<String, Object>> events = new ArrayList<>();
        for (String line : Files.readAllLines(rootPath().resolve("test-vectors/compliance/provider-call-events.jsonl"))) {
            if (!line.isBlank()) events.add(Json.parseObject(line));
        }
        return events;
    }

    @Test
    void verifiesAndRebuildsTheSharedCrossSdkVectors() throws IOException {
        Map<String, Object> register = read("test-vectors/compliance/provider-register.json");
        Map<String, Object> expected = read("test-vectors/compliance/provider-register-export.json");
        assertTrue(DoraProviderRegister.verify(register));
        @SuppressWarnings("unchecked")
        Map<String, Object> registerIntegrity = (Map<String, Object>) register.get("integrity");
        assertEquals(registerIntegrity.get("value"), DoraProviderRegister.digest(register));
        assertTrue(DoraProviderRegister.verifyExport(expected));
        @SuppressWarnings("unchecked")
        Map<String, Object> exportIntegrity = (Map<String, Object>) expected.get("integrity");
        assertEquals(exportIntegrity.get("value"), DoraProviderRegister.exportDigest(expected));

        Map<String, Object> actual = DoraProviderRegister.buildExport(
                expected.get("generatedAt").toString(), register, readEvents());
        assertEquals(expected, actual);
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> providers = (List<Map<String, Object>>) actual.get("providers");
        assertEquals(List.of("orionai", "northstarcloud"),
                providers.stream().map(provider -> provider.get("providerKey").toString()).toList());
        assertFalse(actual.toString().contains("unusedlabs"));
        assertFalse(actual.toString().contains("private prompt content"));
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> routes = (List<Map<String, Object>>) actual.get("routeEvidence");
        assertEquals(List.of(1L, 2L, 1L), routes.stream().map(route -> route.get("attempt")).toList());
        assertEquals("northstar-final-model", routes.get(1).get("model"));
    }

    @Test
    void rejectsTamperingUnknownProviderMalformedEventsAndDuplicateAttempts() throws IOException {
        Map<String, Object> register = copy(read("test-vectors/compliance/provider-register.json"));
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> providers = (List<Map<String, Object>>) register.get("providers");
        providers.get(0).put("annualExpense", 120001.5);
        assertFalse(DoraProviderRegister.verify(register));

        register = read("test-vectors/compliance/provider-register.json");
        List<Map<String, Object>> events = readEvents();
        Map<String, Object> unknown = copy(events.get(1));
        map(unknown.get("data")).put("provider", "unknown-provider");
        Map<String, Object> source = register;
        assertThrows(IllegalArgumentException.class, () -> DoraProviderRegister.buildExport(
                "2026-12-24T20:00:00Z", source, List.of(unknown)));

        Map<String, Object> malformed = copy(events.get(1));
        map(malformed.get("data")).remove("attempt");
        assertThrows(IllegalArgumentException.class, () -> DoraProviderRegister.buildExport(
                "2026-12-24T20:00:00Z", source, List.of(malformed)));

        Map<String, Object> unsupportedType = copy(events.get(0));
        unsupportedType.put("type", "unknown.event");
        assertThrows(IllegalArgumentException.class, () -> DoraProviderRegister.buildExport(
                "2026-12-24T20:00:00Z", source, List.of(unsupportedType)));

        Map<String, Object> duplicate = copy(events.get(1));
        duplicate.put("eventId", "event-call-extra");
        assertThrows(IllegalArgumentException.class, () -> DoraProviderRegister.buildExport(
                "2026-12-24T20:00:00Z", source, List.of(events.get(1), duplicate)));

        assertThrows(IllegalArgumentException.class, () -> DoraProviderRegister.buildExport(
                "2026-12-24T20:00:00Z", source, List.of(events.get(1), copy(events.get(1)))));
    }

    @Test
    void rejectsTamperedRowsDuplicateProviderIdentityAndAcceptsEmptyUsage() throws IOException {
        Map<String, Object> expected = read("test-vectors/compliance/provider-register-export.json");
        Map<String, Object> changed = copy(expected);
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> rows = (List<Map<String, Object>>) changed.get("doraRows");
        rows.get(0).put("B_05.01.0010", "tampered");
        assertFalse(DoraProviderRegister.verifyExport(changed));

        Map<String, Object> register = read("test-vectors/compliance/provider-register.json");
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> providerRecords = (List<Map<String, Object>>) register.get("providers");
        Map<String, Object> duplicateIdentity = copy(providerRecords.get(0));
        duplicateIdentity.put("providerKey", "another-provider");
        assertThrows(IllegalArgumentException.class, () -> DoraProviderRegister.build(
                List.of(providerRecords.get(0), duplicateIdentity)));

        Map<String, Object> empty = DoraProviderRegister.buildExport(
                "2026-12-24T20:00:00Z", register, List.of());
        assertTrue(DoraProviderRegister.verifyExport(empty));
        assertEquals(List.of(), empty.get("providers"));
        assertEquals(List.of(), empty.get("doraRows"));
        assertEquals(List.of(), empty.get("routeEvidence"));
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> map(Object value) {
        return (Map<String, Object>) value;
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> copy(Map<String, Object> value) {
        return (Map<String, Object>) copyValue(value);
    }

    private static Object copyValue(Object value) {
        if (value instanceof Map<?, ?> map) {
            Map<String, Object> result = new LinkedHashMap<>();
            map.forEach((key, item) -> result.put(key.toString(), copyValue(item)));
            return result;
        }
        if (value instanceof List<?> list) {
            List<Object> result = new ArrayList<>();
            list.forEach(item -> result.add(copyValue(item)));
            return result;
        }
        return value;
    }
}
