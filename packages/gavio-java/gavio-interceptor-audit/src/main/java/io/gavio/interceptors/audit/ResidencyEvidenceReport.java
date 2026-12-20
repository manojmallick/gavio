package io.gavio.interceptors.audit;

import io.gavio.trust.ProductionTrust;
import java.time.Instant;
import java.time.OffsetDateTime;
import java.time.format.DateTimeParseException;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;

/** Builds period-bounded metadata-only residency evidence after verifying the full audit chain. */
public final class ResidencyEvidenceReport {

    private static final List<String> OUTCOMES = List.of("allow", "deny", "would_block");

    private ResidencyEvidenceReport() {}

    /**
     * Add the source-chain summary and residency-period summary to a configured Production Trust
     * builder, then build the bundle. The complete chain is checked before any period filtering.
     */
    public static Map<String, Object> build(
            ProductionTrust.Builder builder,
            List<AuditRecord> records,
            String periodStart,
            String periodEnd) {
        if (!AuditChain.verifyChain(records)) {
            throw new IllegalArgumentException("residency evidence requires a complete, verified audit chain");
        }
        Instant start = parsePeriodTimestamp(periodStart, "periodStart");
        Instant end = parsePeriodTimestamp(periodEnd, "periodEnd");
        if (!start.isBefore(end)) {
            throw new IllegalArgumentException("periodStart must be before periodEnd");
        }

        Map<String, Integer> outcomeCounts = emptyOutcomeCounts();
        Map<Region, RegionCounts> regions = new TreeMap<>(Comparator
                .comparing(Region::id)
                .thenComparing(Region::jurisdiction));
        int callsWithResidency = 0;
        int decisionCount = 0;
        for (AuditRecord record : records) {
            Instant timestamp = parseAuditTimestamp(record.timestampUtc());
            if (timestamp.isBefore(start) || !timestamp.isBefore(end)) {
                continue;
            }
            if (!record.dataResidency().isEmpty()) {
                callsWithResidency++;
            }
            for (Map<String, Object> event : record.dataResidency()) {
                Object rawOutcome = event.get("outcome");
                if (!(rawOutcome instanceof String outcome) || !OUTCOMES.contains(outcome)) {
                    throw new IllegalArgumentException("residency audit events require a known outcome");
                }
                Object rawEndpoints = event.get("endpointRegions");
                if (!(rawEndpoints instanceof List<?> endpoints)) {
                    throw new IllegalArgumentException("residency audit events require endpointRegions lists");
                }
                outcomeCounts.put(outcome, outcomeCounts.get(outcome) + 1);
                decisionCount++;
                Set<Region> seen = new LinkedHashSet<>();
                for (Object rawEndpoint : endpoints) {
                    if (!(rawEndpoint instanceof Map<?, ?> endpoint)) {
                        throw new IllegalArgumentException("endpoint regions must be objects");
                    }
                    Object rawId = endpoint.get("id");
                    Object rawJurisdiction = endpoint.get("jurisdiction");
                    if (!(rawId instanceof String id) || id.isBlank()
                            || !(rawJurisdiction instanceof String jurisdiction) || jurisdiction.isBlank()) {
                        throw new IllegalArgumentException("endpoint regions require id and jurisdiction strings");
                    }
                    Region region = new Region(
                            id.trim().toLowerCase(Locale.ROOT), jurisdiction.trim().toLowerCase(Locale.ROOT));
                    if (seen.add(region)) {
                        regions.computeIfAbsent(region, ignored -> new RegionCounts()).add(outcome);
                    }
                }
            }
        }

        List<Map<String, Object>> regionSummaries = new ArrayList<>();
        for (Map.Entry<Region, RegionCounts> entry : regions.entrySet()) {
            Map<String, Object> region = new LinkedHashMap<>();
            region.put("id", entry.getKey().id());
            region.put("jurisdiction", entry.getKey().jurisdiction());
            region.put("decisionCount", entry.getValue().decisionCount);
            region.put("outcomeCounts", entry.getValue().outcomeCounts);
            regionSummaries.add(region);
        }

        Map<String, Object> residencyPeriod = new LinkedHashMap<>();
        residencyPeriod.put("periodStart", periodStart);
        residencyPeriod.put("periodEnd", periodEnd);
        residencyPeriod.put("callsWithResidency", callsWithResidency);
        residencyPeriod.put("decisionCount", decisionCount);
        residencyPeriod.put("outcomeCounts", outcomeCounts);
        residencyPeriod.put("regions", regionSummaries);

        String headHash = records.isEmpty() ? "" : records.get(0).contentHash();
        String tailHash = records.isEmpty() ? "" : records.get(records.size() - 1).contentHash();
        return builder
                .auditChain(records.size(), true, headHash, tailHash)
                .residencyPeriod(residencyPeriod)
                .build();
    }

    private static Instant parsePeriodTimestamp(String value, String field) {
        if (value == null || !value.matches("\\d{4}-\\d{2}-\\d{2}T\\d{2}:\\d{2}:\\d{2}(?:\\.\\d{1,3})?Z")) {
            throw new IllegalArgumentException(field + " must be an ISO 8601 UTC timestamp ending in Z");
        }
        try {
            return Instant.parse(value);
        } catch (DateTimeParseException error) {
            throw new IllegalArgumentException(field + " must be an ISO 8601 UTC timestamp ending in Z", error);
        }
    }

    private static Instant parseAuditTimestamp(String value) {
        try {
            return Instant.parse(value);
        } catch (DateTimeParseException ignored) {
            try {
                return OffsetDateTime.parse(value).toInstant();
            } catch (DateTimeParseException error) {
                throw new IllegalArgumentException("audit record timestamp must include a timezone", error);
            }
        }
    }

    private static Map<String, Integer> emptyOutcomeCounts() {
        Map<String, Integer> counts = new LinkedHashMap<>();
        for (String outcome : OUTCOMES) {
            counts.put(outcome, 0);
        }
        return counts;
    }

    private record Region(String id, String jurisdiction) {}

    private static final class RegionCounts {
        private int decisionCount;
        private final Map<String, Integer> outcomeCounts = emptyOutcomeCounts();

        private void add(String outcome) {
            decisionCount++;
            outcomeCounts.put(outcome, outcomeCounts.get(outcome) + 1);
        }
    }
}
