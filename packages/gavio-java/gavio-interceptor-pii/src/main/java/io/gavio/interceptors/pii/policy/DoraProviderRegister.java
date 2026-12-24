package io.gavio.interceptors.pii.policy;

import io.gavio.json.CanonicalJson;
import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.Instant;
import java.time.format.DateTimeParseException;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.regex.Pattern;

/** DORA B_05.01 provider rows derived from observed Gavio provider calls. */
public final class DoraProviderRegister {

    public static final String SCHEMA_VERSION = "1.0.0";
    public static final String EXPORT_SCHEMA_VERSION = "1.0.0";
    public static final String SCHEMA_URI = "https://gavio.io/schema/DoraProviderRegister.v1.json";
    public static final String EXPORT_SCHEMA_URI = "https://gavio.io/schema/DoraProviderRegisterExport.v1.json";
    public static final String ASSURANCE_NOTICE =
            "Provider details are operator-supplied and route evidence covers only the supplied Gavio "
                    + "runtime events. This B_05.01 input is not a complete DORA register of information, "
                    + "legal advice, or a compliance determination.";

    private static final Pattern UTC_TIMESTAMP = Pattern.compile(
            "[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\\.[0-9]{1,3})?Z");
    private static final Pattern DIGEST = Pattern.compile("[0-9a-f]{64}");
    private static final Pattern PROVIDER_KEY = Pattern.compile("[a-z][a-z0-9._-]{0,63}");
    private static final Pattern COUNTRY = Pattern.compile("[A-Z]{2}");
    private static final Pattern CURRENCY = Pattern.compile("[A-Z]{3}");
    private static final Set<String> ID_TYPES = Set.of("LEI", "EUID", "CRN", "VAT", "PNR", "NIN");
    private static final Set<String> LEGAL_ID_TYPES = Set.of("LEI", "EUID");
    private static final Set<String> PERSON_TYPES = Set.of("legal_person", "individual_business");
    private static final Set<String> INSPECTOR_EVENT_TYPES = Set.of(
            "trace.start", "interceptor.before.start", "interceptor.before.end", "provider.call.start",
            "provider.call.end", "interceptor.after.start", "interceptor.after.end", "trace.end",
            "trace.error", "cache.decision", "reliability.event", "governance.event", "stream.first_token", "stream.chunk");
    private static final Set<String> REGISTER_ROOT_KEYS = Set.of("$schema", "schemaVersion", "providers", "integrity");
    private static final Set<String> EXPORT_ROOT_KEYS = Set.of(
            "$schema", "schemaVersion", "assuranceNotice", "generatedAt", "templateCode",
            "providerRegisterDigest", "providers", "doraRows", "routeEvidence", "integrity");
    private static final Set<String> PROVIDER_REQUIRED_KEYS = Set.of(
            "providerKey", "identificationCode", "identificationCodeType", "legalName", "latinName",
            "personType", "headquartersCountry", "annualExpense", "currency");
    private static final Set<String> PROVIDER_ALLOWED_KEYS = Set.of(
            "providerKey", "identificationCode", "identificationCodeType", "additionalIdentificationCode",
            "additionalIdentificationCodeType", "legalName", "latinName", "personType", "headquartersCountry",
            "annualExpense", "currency", "ultimateParentIdentificationCode", "ultimateParentIdentificationCodeType");
    private static final Set<String> ROUTE_KEYS = Set.of("eventId", "traceId", "providerKey", "model", "attempt");
    private static final List<String> DORA_COLUMN_ORDER = List.of(
            "B_05.01.0010", "B_05.01.0020", "B_05.01.0030", "B_05.01.0040",
            "B_05.01.0050", "B_05.01.0060", "B_05.01.0070", "B_05.01.0080",
            "B_05.01.0090", "B_05.01.0100", "B_05.01.0110", "B_05.01.0120");

    private DoraProviderRegister() {
    }

    /** Build a versioned, tamper-evident source register from operator-supplied records. */
    public static Map<String, Object> build(List<Map<String, Object>> providers) {
        List<Map<String, Object>> copied = copyMapList(providers);
        validateProviders(copied);
        Map<String, Object> register = new LinkedHashMap<>();
        register.put("$schema", SCHEMA_URI);
        register.put("schemaVersion", SCHEMA_VERSION);
        register.put("providers", copied);
        Map<String, Object> integrity = new LinkedHashMap<>();
        integrity.put("algorithm", "sha256");
        integrity.put("value", null);
        register.put("integrity", integrity);
        integrity.put("value", digest(register));
        return register;
    }

    /** Return whether provider records and their canonical SHA-256 digest are valid. */
    public static boolean verify(Map<String, Object> register) {
        if (!validRegisterShape(register, false)) return false;
        try {
            validateProviders(mapList(register.get("providers")));
            return digest(register).equals(integrityValue(register));
        } catch (RuntimeException error) {
            return false;
        }
    }

    /** Return the register digest with integrity.value set to JSON null. */
    public static String digest(Map<String, Object> register) {
        if (!validRegisterShape(register, true)) {
            throw new IllegalArgumentException("invalid DORA provider register structure");
        }
        @SuppressWarnings("unchecked")
        Map<String, Object> payload = (Map<String, Object>) copy(register);
        map(payload.get("integrity")).put("value", null);
        return sha256(payload);
    }

    /** Build B_05.01 provider rows and per-call evidence from Inspector events. */
    public static Map<String, Object> buildExport(
            String generatedAt,
            Map<String, Object> providerRegister,
            List<Map<String, Object>> events) {
        if (!verify(providerRegister)) throw new IllegalArgumentException("DORA provider register failed verification");
        if (!validTimestamp(generatedAt)) {
            throw new IllegalArgumentException("generatedAt must be an ISO 8601 UTC timestamp ending in Z");
        }
        List<Map<String, Object>> registerProviders = mapList(providerRegister.get("providers"));
        Map<String, Map<String, Object>> providerIndex = new LinkedHashMap<>();
        for (Map<String, Object> provider : registerProviders) {
            providerIndex.put(string(provider.get("providerKey")), provider);
        }
        List<Map<String, Object>> routes = routeEvidence(events, providerIndex);
        Set<String> observedKeys = new HashSet<>();
        for (Map<String, Object> route : routes) observedKeys.add(string(route.get("providerKey")));
        List<Map<String, Object>> usedProviders = new ArrayList<>();
        List<Map<String, Object>> rows = new ArrayList<>();
        for (Map<String, Object> provider : registerProviders) {
            if (observedKeys.contains(string(provider.get("providerKey")))) {
                Map<String, Object> copied = copyMap(provider);
                usedProviders.add(copied);
                rows.add(doraRow(copied));
            }
        }

        Map<String, Object> result = new LinkedHashMap<>();
        result.put("$schema", EXPORT_SCHEMA_URI);
        result.put("schemaVersion", EXPORT_SCHEMA_VERSION);
        result.put("assuranceNotice", ASSURANCE_NOTICE);
        result.put("generatedAt", generatedAt);
        result.put("templateCode", "B_05.01");
        result.put("providerRegisterDigest", integrityValue(providerRegister));
        result.put("providers", usedProviders);
        result.put("doraRows", rows);
        result.put("routeEvidence", routes);
        Map<String, Object> integrity = new LinkedHashMap<>();
        integrity.put("algorithm", "sha256");
        integrity.put("value", null);
        result.put("integrity", integrity);
        integrity.put("value", exportDigest(result));
        return result;
    }

    /** Verify provider mappings, observed-key coverage, route evidence, and digest. */
    public static boolean verifyExport(Map<String, Object> export) {
        if (!validExportShape(export, false)) return false;
        try {
            List<Map<String, Object>> providers = mapList(export.get("providers"));
            validateProviders(providers);
            Map<String, Map<String, Object>> providerIndex = new LinkedHashMap<>();
            for (Map<String, Object> provider : providers) {
                providerIndex.put(string(provider.get("providerKey")), provider);
            }
            List<Map<String, Object>> expectedRows = new ArrayList<>();
            for (Map<String, Object> provider : providers) expectedRows.add(doraRow(provider));
            if (!expectedRows.equals(mapList(export.get("doraRows")))) return false;
            Set<String> observedKeys = validateRouteEvidence(mapList(export.get("routeEvidence")), providerIndex);
            if (!observedKeys.equals(providerIndex.keySet())) return false;
            return exportDigest(export).equals(integrityValue(export));
        } catch (RuntimeException error) {
            return false;
        }
    }

    /** Return the export digest with integrity.value set to JSON null. */
    public static String exportDigest(Map<String, Object> export) {
        if (!validExportShape(export, true)) {
            throw new IllegalArgumentException("invalid DORA provider register export structure");
        }
        @SuppressWarnings("unchecked")
        Map<String, Object> payload = (Map<String, Object>) copy(export);
        map(payload.get("integrity")).put("value", null);
        return sha256(payload);
    }

    private static List<Map<String, Object>> routeEvidence(
            List<Map<String, Object>> events,
            Map<String, Map<String, Object>> providerIndex) {
        Set<String> eventIds = new HashSet<>();
        Set<List<Object>> traceAttempts = new HashSet<>();
        List<Map<String, Object>> routes = new ArrayList<>();
        int index = 0;
        for (Map<String, Object> event : events) {
            index++;
            if (!"1.0".equals(event.get("schemaVersion"))
                    || !nonempty(event.get("eventId"))
                    || !nonempty(event.get("traceId"))
                    || !nonempty(event.get("type"))
                    || !nonnegativeInteger(event.get("tNs"))
                    || !nonnegativeInteger(event.get("seq"))
                    || !(event.get("data") instanceof Map<?, ?>)) {
                throw new IllegalArgumentException("runtime event " + index + " has a malformed Inspector event envelope");
            }
            String eventId = string(event.get("eventId"));
            String traceId = string(event.get("traceId"));
            String eventType = string(event.get("type"));
            if (!INSPECTOR_EVENT_TYPES.contains(eventType)) {
                throw new IllegalArgumentException("runtime event " + eventId
                        + " has an unsupported Inspector event type: " + eventType);
            }
            if (!eventIds.add(eventId)) throw new IllegalArgumentException("duplicate runtime event ID: " + eventId);
            if (!"provider.call.start".equals(eventType)) continue;
            Map<String, Object> data = map(event.get("data"));
            Object providerKeyValue = data.get("provider");
            Object modelValue = data.get("model");
            Object attemptValue = data.get("attempt");
            if (!nonempty(providerKeyValue) || !nonempty(modelValue) || !positiveInteger(attemptValue)) {
                throw new IllegalArgumentException("provider.call.start event " + eventId + " is malformed");
            }
            String providerKey = string(providerKeyValue);
            if (!providerIndex.containsKey(providerKey)) {
                throw new IllegalArgumentException(
                        "provider.call.start event " + eventId + " uses unknown provider key: " + providerKey);
            }
            long attempt = integerValue((Number) attemptValue);
            if (!traceAttempts.add(List.of(traceId, attempt))) {
                throw new IllegalArgumentException("duplicate provider call attempt " + attempt + " in trace " + traceId);
            }
            Map<String, Object> route = new LinkedHashMap<>();
            route.put("eventId", eventId);
            route.put("traceId", traceId);
            route.put("providerKey", providerKey);
            route.put("model", string(modelValue));
            route.put("attempt", attempt);
            routes.add(route);
        }
        routes.sort(routeComparator());
        return routes;
    }

    private static Set<String> validateRouteEvidence(
            List<Map<String, Object>> routes,
            Map<String, Map<String, Object>> providerIndex) {
        Set<String> eventIds = new HashSet<>();
        Set<List<Object>> attempts = new HashSet<>();
        Set<String> observed = new LinkedHashSet<>();
        List<Map<String, Object>> sorted = new ArrayList<>(routes);
        sorted.sort(routeComparator());
        if (!sorted.equals(routes)) throw new IllegalArgumentException("routeEvidence is not deterministically sorted");
        for (Map<String, Object> route : routes) {
            if (!route.keySet().equals(ROUTE_KEYS)
                    || !nonempty(route.get("eventId")) || !nonempty(route.get("traceId"))
                    || !nonempty(route.get("providerKey")) || !nonempty(route.get("model"))
                    || !positiveInteger(route.get("attempt"))) {
                throw new IllegalArgumentException("routeEvidence entry is malformed");
            }
            String eventId = string(route.get("eventId"));
            String traceId = string(route.get("traceId"));
            String providerKey = string(route.get("providerKey"));
            long attempt = integerValue((Number) route.get("attempt"));
            if (!eventIds.add(eventId)) throw new IllegalArgumentException("duplicate runtime event ID: " + eventId);
            if (!providerIndex.containsKey(providerKey)) {
                throw new IllegalArgumentException("routeEvidence uses unknown provider key: " + providerKey);
            }
            if (!attempts.add(List.of(traceId, attempt))) {
                throw new IllegalArgumentException("duplicate provider call attempt " + attempt + " in trace " + traceId);
            }
            observed.add(providerKey);
        }
        return observed;
    }

    private static Comparator<Map<String, Object>> routeComparator() {
        return (left, right) -> {
            int trace = compareCodePoints(string(left.get("traceId")), string(right.get("traceId")));
            if (trace != 0) return trace;
            int attempt = Long.compare(
                    integerValue((Number) left.get("attempt")), integerValue((Number) right.get("attempt")));
            return attempt != 0
                    ? attempt
                    : compareCodePoints(string(left.get("eventId")), string(right.get("eventId")));
        };
    }

    private static void validateProviders(List<Map<String, Object>> providers) {
        Set<String> providerKeys = new HashSet<>();
        Set<String> identities = new HashSet<>();
        for (Map<String, Object> provider : providers) {
            if (!provider.keySet().containsAll(PROVIDER_REQUIRED_KEYS)
                    || !PROVIDER_ALLOWED_KEYS.containsAll(provider.keySet())) {
                throw new IllegalArgumentException("provider register entry has missing or unsupported fields");
            }
            Object keyValue = provider.get("providerKey");
            if (!(keyValue instanceof String key) || !PROVIDER_KEY.matcher(key).matches()) {
                throw new IllegalArgumentException("providerKey must be a lowercase provider key");
            }
            if (!providerKeys.add(key)) throw new IllegalArgumentException("duplicate provider key: " + key);
            for (String field : List.of("identificationCode", "legalName", "latinName")) {
                if (!nonempty(provider.get(field))) {
                    throw new IllegalArgumentException(field + " must be a non-empty string for " + key);
                }
            }
            Object identificationTypeValue = provider.get("identificationCodeType");
            Object personTypeValue = provider.get("personType");
            if (!(identificationTypeValue instanceof String identificationType) || !ID_TYPES.contains(identificationType)) {
                throw new IllegalArgumentException("unsupported identificationCodeType for " + key);
            }
            if (!(personTypeValue instanceof String personType) || !PERSON_TYPES.contains(personType)) {
                throw new IllegalArgumentException("unsupported personType for " + key);
            }
            if ("legal_person".equals(personType) && !LEGAL_ID_TYPES.contains(identificationType)) {
                throw new IllegalArgumentException("legal person " + key + " must use LEI or EUID");
            }
            if (!(provider.get("headquartersCountry") instanceof String country) || !COUNTRY.matcher(country).matches()) {
                throw new IllegalArgumentException("headquartersCountry must be an uppercase ISO alpha-2 code for " + key);
            }
            if (!(provider.get("currency") instanceof String currency) || !CURRENCY.matcher(currency).matches()) {
                throw new IllegalArgumentException("currency must be an uppercase ISO alpha-3 code for " + key);
            }
            Object expenseValue = provider.get("annualExpense");
            if (!(expenseValue instanceof Number expense) || !Double.isFinite(expense.doubleValue()) || expense.doubleValue() < 0) {
                throw new IllegalArgumentException("annualExpense must be a finite non-negative number for " + key);
            }
            validateOptionalPair(provider, "additionalIdentificationCode", "additionalIdentificationCodeType", key, personType);
            validateOptionalPair(provider, "ultimateParentIdentificationCode", "ultimateParentIdentificationCodeType", key, personType);
            addIdentity(identities, identificationType, string(provider.get("identificationCode")));
            if (provider.containsKey("additionalIdentificationCode")) {
                addIdentity(identities, string(provider.get("additionalIdentificationCodeType")),
                        string(provider.get("additionalIdentificationCode")));
            }
        }
    }

    private static void validateOptionalPair(
            Map<String, Object> provider, String codeKey, String typeKey, String providerKey, String personType) {
        boolean hasCode = provider.containsKey(codeKey);
        boolean hasType = provider.containsKey(typeKey);
        if (hasCode != hasType) {
            throw new IllegalArgumentException(codeKey + " and " + typeKey + " must be supplied together for " + providerKey);
        }
        if (hasCode && !nonempty(provider.get(codeKey))) {
            throw new IllegalArgumentException(codeKey + " must be a non-empty string for " + providerKey);
        }
        if (hasType) {
            Object typeValue = provider.get(typeKey);
            if (!(typeValue instanceof String type) || !ID_TYPES.contains(type)) {
                throw new IllegalArgumentException("unsupported " + typeKey + " for " + providerKey);
            }
            if ("additionalIdentificationCode".equals(codeKey)
                    && "legal_person".equals(personType) && !LEGAL_ID_TYPES.contains(type)) {
                throw new IllegalArgumentException("legal person " + providerKey + " must use LEI or EUID for the additional code");
            }
        }
    }

    private static void addIdentity(Set<String> identities, String type, String value) {
        if (!identities.add(CanonicalJson.write(List.of(type, value)))) {
            throw new IllegalArgumentException("duplicate provider identity: " + type + "/" + value);
        }
    }

    private static Map<String, Object> doraRow(Map<String, Object> provider) {
        Map<String, Object> values = new LinkedHashMap<>();
        values.put("B_05.01.0010", provider.get("identificationCode"));
        values.put("B_05.01.0020", provider.get("identificationCodeType"));
        values.put("B_05.01.0050", provider.get("legalName"));
        values.put("B_05.01.0060", provider.get("latinName"));
        values.put("B_05.01.0070", "legal_person".equals(provider.get("personType"))
                ? "Legal person, excluding individuals acting in business capacity"
                : "Individual acting in a business capacity");
        values.put("B_05.01.0080", provider.get("headquartersCountry"));
        values.put("B_05.01.0090", provider.get("currency"));
        values.put("B_05.01.0100", provider.get("annualExpense"));
        if (provider.containsKey("additionalIdentificationCode")) {
            values.put("B_05.01.0030", provider.get("additionalIdentificationCode"));
            values.put("B_05.01.0040", provider.get("additionalIdentificationCodeType"));
        }
        if (provider.containsKey("ultimateParentIdentificationCode")) {
            values.put("B_05.01.0110", provider.get("ultimateParentIdentificationCode"));
            values.put("B_05.01.0120", provider.get("ultimateParentIdentificationCodeType"));
        }
        Map<String, Object> row = new LinkedHashMap<>();
        for (String column : DORA_COLUMN_ORDER) if (values.containsKey(column)) row.put(column, values.get(column));
        return row;
    }

    private static boolean validRegisterShape(Map<String, Object> value, boolean allowEmptyDigest) {
        if (value == null || !value.keySet().equals(REGISTER_ROOT_KEYS)
                || !SCHEMA_URI.equals(value.get("$schema")) || !SCHEMA_VERSION.equals(value.get("schemaVersion"))
                || !(value.get("providers") instanceof List<?>)) return false;
        return validIntegrity(value.get("integrity"), allowEmptyDigest);
    }

    private static boolean validExportShape(Map<String, Object> value, boolean allowEmptyDigest) {
        if (value == null || !value.keySet().equals(EXPORT_ROOT_KEYS)
                || !EXPORT_SCHEMA_URI.equals(value.get("$schema"))
                || !EXPORT_SCHEMA_VERSION.equals(value.get("schemaVersion"))
                || !ASSURANCE_NOTICE.equals(value.get("assuranceNotice"))
                || !validTimestamp(value.get("generatedAt"))
                || !"B_05.01".equals(value.get("templateCode"))
                || !(value.get("providerRegisterDigest") instanceof String sourceDigest)
                || !DIGEST.matcher(sourceDigest).matches()
                || !(value.get("providers") instanceof List<?>)
                || !(value.get("doraRows") instanceof List<?>)
                || !(value.get("routeEvidence") instanceof List<?>)) return false;
        return validIntegrity(value.get("integrity"), allowEmptyDigest);
    }

    private static boolean validIntegrity(Object value, boolean allowEmptyDigest) {
        if (!(value instanceof Map<?, ?> integrity)
                || !integrity.keySet().equals(Set.of("algorithm", "value"))
                || !"sha256".equals(integrity.get("algorithm"))) return false;
        Object digest = integrity.get("value");
        return digest == null ? allowEmptyDigest : digest instanceof String text && DIGEST.matcher(text).matches();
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

    private static boolean nonempty(Object value) {
        return value instanceof String text && !text.isBlank();
    }

    private static boolean nonnegativeInteger(Object value) {
        if (!(value instanceof Number number)) return false;
        try {
            BigDecimal decimal = new BigDecimal(number.toString()).stripTrailingZeros();
            return decimal.signum() >= 0 && decimal.scale() <= 0;
        } catch (NumberFormatException error) {
            return false;
        }
    }

    private static boolean positiveInteger(Object value) {
        if (!(value instanceof Number number)) return false;
        try {
            BigDecimal decimal = new BigDecimal(number.toString()).stripTrailingZeros();
            return decimal.signum() > 0 && decimal.scale() <= 0;
        } catch (NumberFormatException error) {
            return false;
        }
    }

    private static long integerValue(Number number) {
        return new BigDecimal(number.toString()).longValueExact();
    }

    private static String integrityValue(Map<String, Object> document) {
        return string(map(document.get("integrity")).get("value"));
    }

    private static String string(Object value) {
        if (!(value instanceof String text)) throw new IllegalArgumentException("expected string");
        return text;
    }

    private static int compareCodePoints(String left, String right) {
        int leftIndex = 0;
        int rightIndex = 0;
        while (leftIndex < left.length() && rightIndex < right.length()) {
            int leftCodePoint = left.codePointAt(leftIndex);
            int rightCodePoint = right.codePointAt(rightIndex);
            if (leftCodePoint != rightCodePoint) return Integer.compare(leftCodePoint, rightCodePoint);
            leftIndex += Character.charCount(leftCodePoint);
            rightIndex += Character.charCount(rightCodePoint);
        }
        return Integer.compare(left.length() - leftIndex, right.length() - rightIndex);
    }

    private static List<Map<String, Object>> mapList(Object value) {
        if (!(value instanceof List<?> list)) throw new IllegalArgumentException("expected array");
        List<Map<String, Object>> result = new ArrayList<>();
        for (Object item : list) result.add(map(item));
        return result;
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> map(Object value) {
        if (!(value instanceof Map<?, ?> raw)) throw new IllegalArgumentException("expected object");
        for (Object key : raw.keySet()) if (!(key instanceof String)) throw new IllegalArgumentException("object keys must be strings");
        return (Map<String, Object>) raw;
    }

    private static List<Map<String, Object>> copyMapList(List<Map<String, Object>> value) {
        if (value == null) throw new IllegalArgumentException("providers must be an array");
        List<Map<String, Object>> result = new ArrayList<>();
        for (Map<String, Object> item : value) result.add(copyMap(item));
        return result;
    }

    private static Map<String, Object> copyMap(Map<String, Object> value) {
        @SuppressWarnings("unchecked")
        Map<String, Object> result = (Map<String, Object>) copy(value);
        return result;
    }

    private static Object copy(Object value) {
        if (value instanceof Map<?, ?> source) {
            Map<String, Object> result = new LinkedHashMap<>();
            for (Map.Entry<?, ?> item : source.entrySet()) {
                if (!(item.getKey() instanceof String key)) throw new IllegalArgumentException("object keys must be strings");
                result.put(key, copy(item.getValue()));
            }
            return result;
        }
        if (value instanceof List<?> source) {
            List<Object> result = new ArrayList<>();
            for (Object item : source) result.add(copy(item));
            return result;
        }
        if (value instanceof Number number && !Double.isFinite(number.doubleValue())) {
            throw new IllegalArgumentException("JSON number must be finite");
        }
        return value;
    }

    private static String sha256(Object payload) {
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256")
                    .digest(CanonicalJson.write(payload).getBytes(StandardCharsets.UTF_8));
            StringBuilder result = new StringBuilder(digest.length * 2);
            for (byte item : digest) result.append(String.format("%02x", item & 0xff));
            return result.toString();
        } catch (NoSuchAlgorithmException error) {
            throw new IllegalStateException("SHA-256 is unavailable", error);
        }
    }
}
