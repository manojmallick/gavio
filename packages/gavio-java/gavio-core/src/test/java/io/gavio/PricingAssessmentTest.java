package io.gavio;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

import io.gavio.json.Json;
import io.gavio.types.TokenUsage;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;

class PricingAssessmentTest {

    @Test
    void sharedPricingVectorsMatchExpectedStatusAndAmount() throws IOException {
        Path vectorPath = findVector();
        Map<String, Object> root = Json.parseObject(Files.readString(vectorPath));
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> cases = (List<Map<String, Object>>) root.get("cases");
        for (Map<String, Object> vector : cases) {
            List<PricingProvider.RateCard> cards = readCards(vector);
            PricingProvider pricing = new PricingProvider(null, cards);
            @SuppressWarnings("unchecked")
            Map<String, Object> rawUsage = (Map<String, Object>) vector.get("usage");
            PricingProvider.UsageBreakdown usage = new PricingProvider.UsageBreakdown(
                    number(rawUsage.get("inputTokens")), number(rawUsage.get("outputTokens")),
                    number(rawUsage.getOrDefault("cacheReadTokens", 0)),
                    number(rawUsage.getOrDefault("cacheWriteTokens", 0)),
                    String.valueOf(rawUsage.getOrDefault("inputBasis", "exclusive")));
            PricingProvider.Assessment result = pricing.assess(
                    String.valueOf(vector.get("model")), usage, null, "chat", null);
            @SuppressWarnings("unchecked")
            Map<String, Object> expected = (Map<String, Object>) vector.get("expected");
            assertEquals(expected.get("status"), result.status(), String.valueOf(vector.get("id")));
            assertEquals(expected.getOrDefault("amount", expected.get("amountUsd")), result.amount(), String.valueOf(vector.get("id")));
            assertEquals(expected.get("amountUsd"), result.amountUsd(), String.valueOf(vector.get("id")));
            assertEquals(expected.get("matchedModel"), result.matchedModel(), String.valueOf(vector.get("id")));
            if (expected.containsKey("rateCardDigest")) assertEquals(expected.get("rateCardDigest"), result.rateCardDigest());
            if (expected.containsKey("resolutionSource")) assertEquals(expected.get("resolutionSource"), result.resolutionSource());
            if (expected.containsKey("requestedModel")) assertEquals(expected.get("requestedModel"), result.requestedModel());
            if (expected.containsKey("provider")) assertEquals(expected.get("provider"), result.provider());
            if (expected.containsKey("rateComponents")) assertEquals(expected.get("rateComponents"), result.toMap().get("rateComponents"));
        }
    }

    @Test
    void unknownTypedAssessmentIsNullButLegacyEstimateIsStable() {
        PricingProvider pricing = new PricingProvider();
        PricingProvider.Assessment result = pricing.assess("unlisted-model", new TokenUsage(1000, 1000));
        assertEquals("unknown", result.status());
        assertNull(result.amountUsd());
        assertEquals(0.0, pricing.estimate("unlisted-model", new TokenUsage(1000, 1000)), 1e-9);
    }

    @Test
    void operationScopeAndPrecisionAreExplicit() {
        PricingProvider.RateCard card = new PricingProvider.RateCard(
                "embedding-dev", "dev-model", "0.1", "0", 10, "USD", null, null, null,
                null, null, "synthetic", "synthetic", false, List.of(), List.of("embedding"));
        PricingProvider pricing = new PricingProvider(null, List.of(card));
        assertEquals("unknown", pricing.assess("dev-model", new PricingProvider.UsageBreakdown(1, 0), null, "chat", null).status());
        assertEquals("0.010000000000", pricing.assess("dev-model", new PricingProvider.UsageBreakdown(1, 0), null, "embedding", null).amountUsd());
        assertEquals("priced", pricing.assess("gemini-1.5-flash", new TokenUsage(1, 0)).status());
    }

    @Test
    void assessmentRetainsRequestedDeploymentAndValuationMetadata() {
        PricingProvider.RateCard card = new PricingProvider.RateCard(
                "scoped-card", "actual-model-v2", "0.0025", "0.010", 1000, "USD", "azure_openai",
                null, null, "2026-07-01", "2027-01-01", "synthetic", "synthetic", false,
                List.of(), List.of("chat"));
        PricingProvider pricing = new PricingProvider(null, List.of(card));
        PricingProvider.Assessment result = pricing.assess("actual-model-v2", new PricingProvider.UsageBreakdown(1000, 100),
                "azure_openai", "chat", "2026-08-01T00:00:00Z", "deployment-prod");
        assertEquals("0.003500000000", result.amount());
        assertEquals("deployment-prod", result.requestedModel());
        assertEquals("azure_openai", result.provider());
        assertEquals("rate-card", result.resolutionSource());
        assertEquals("2026-08-01T00:00:00Z", result.valuationTime());
        assertEquals("2026-07-01", result.effectiveFrom());
        assertEquals("2027-01-01", result.effectiveTo());
        assertTrue(result.rateCardDigest().matches("^sha256:[a-f0-9]{64}$"));
        assertEquals(List.of(
                new PricingProvider.RateComponent("uncached-input", 1000, "0.0025", 1000),
                new PricingProvider.RateComponent("cache-read", 0, null, 1000),
                new PricingProvider.RateComponent("cache-write", 0, null, 1000),
                new PricingProvider.RateComponent("output", 100, "0.01", 1000)), result.rateComponents());
    }

    @Test
    void scientificNotationRateIsNormalizedToExactDecimal() {
        PricingProvider.RateCard card = new PricingProvider.RateCard("tiny", "tiny-model", "1e-7", "0");
        PricingProvider pricing = new PricingProvider(null, List.of(card));
        assertEquals("0.000000100000", pricing.assess("tiny-model", new TokenUsage(1000, 0)).amount());
    }

    private static long number(Object value) {
        return value instanceof Number number ? number.longValue() : 0L;
    }

    private static List<PricingProvider.RateCard> readCards(Map<String, Object> vector) {
        Object raw = vector.get("rateCards");
        if (!(raw instanceof List<?> list)) return List.of();
        List<PricingProvider.RateCard> cards = new ArrayList<>();
        for (Object value : list) {
            @SuppressWarnings("unchecked")
            Map<String, Object> item = (Map<String, Object>) value;
            cards.add(new PricingProvider.RateCard(
                    String.valueOf(item.get("cardId")), String.valueOf(item.get("model")),
                    String.valueOf(item.get("inputPerUnit")), String.valueOf(item.get("outputPerUnit")),
                    item.containsKey("unitTokens") ? number(item.get("unitTokens")) : 1000,
                    String.valueOf(item.getOrDefault("currency", "USD")),
                    nullableString(item.get("provider")), nullableString(item.get("cacheReadPerUnit")),
                    nullableString(item.get("cacheWritePerUnit")), nullableString(item.get("effectiveFrom")),
                    nullableString(item.get("effectiveTo")), String.valueOf(item.getOrDefault("source", "caller-supplied")),
                    String.valueOf(item.getOrDefault("verification", "unverified")),
                    Boolean.TRUE.equals(item.get("explicitlyFree")), strings(item.get("aliases")), strings(item.get("operations"))));
        }
        return cards;
    }

    private static String nullableString(Object value) {
        return value instanceof String text ? text : null;
    }

    private static List<String> strings(Object value) {
        if (!(value instanceof List<?> list)) return List.of();
        return list.stream().map(String::valueOf).toList();
    }

    private static Path findVector() {
        Path current = Path.of("").toAbsolutePath();
        while (current != null) {
            Path candidate = current.resolve("test-vectors/cost-governance/pricing-assessments.json");
            if (Files.isRegularFile(candidate)) return candidate;
            current = current.getParent();
        }
        throw new IllegalStateException("shared pricing vector was not found from the repository root");
    }
}
