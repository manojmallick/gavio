package io.gavio;

import io.gavio.types.TokenUsage;
import java.math.BigDecimal;
import java.math.RoundingMode;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.LocalDate;
import java.time.format.DateTimeParseException;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.logging.Logger;

/**
 * Exact, explainable cost assessment with a backward-compatible numeric API.
 *
 * <p>Bundled rates preserve the historical static table and are explicitly marked
 * unverified. New accounting paths should use {@link #assess} so unknown prices
 * cannot be mistaken for a free call.
 */
public final class PricingProvider {

    private static final Logger LOG = Logger.getLogger("gavio.pricing");
    private static final Map<String, double[]> DEFAULT_PRICES = new HashMap<>();
    private static final BigDecimal AMOUNT_QUANTUM = new BigDecimal("0.000000000001");

    static {
        DEFAULT_PRICES.put("gpt-4o", new double[] {0.0025, 0.010});
        DEFAULT_PRICES.put("gpt-4o-mini", new double[] {0.00015, 0.0006});
        DEFAULT_PRICES.put("openai/gpt-4o", new double[] {0.0025, 0.010});
        DEFAULT_PRICES.put("openai/gpt-4o-mini", new double[] {0.00015, 0.0006});
        DEFAULT_PRICES.put("o1", new double[] {0.015, 0.060});
        DEFAULT_PRICES.put("o1-mini", new double[] {0.0011, 0.0044});
        DEFAULT_PRICES.put("claude-sonnet-4-6", new double[] {0.003, 0.015});
        DEFAULT_PRICES.put("claude-sonnet-4-20250514", new double[] {0.003, 0.015});
        DEFAULT_PRICES.put("claude-haiku-4-5", new double[] {0.0008, 0.004});
        DEFAULT_PRICES.put("claude-opus-4-1", new double[] {0.015, 0.075});
        DEFAULT_PRICES.put("gemini-2.0-flash", new double[] {0.0001, 0.0004});
        DEFAULT_PRICES.put("gemini-1.5-flash", new double[] {0.000075, 0.0003});
        DEFAULT_PRICES.put("gemini-1.5-pro", new double[] {0.00125, 0.005});
        DEFAULT_PRICES.put("mock", new double[] {0.0, 0.0});
    }

    public record RateCard(
            String cardId,
            String model,
            String inputPerUnit,
            String outputPerUnit,
            long unitTokens,
            String currency,
            String provider,
            String cacheReadPerUnit,
            String cacheWritePerUnit,
            String effectiveFrom,
            String effectiveTo,
            String source,
            String verification,
            boolean explicitlyFree,
            List<String> aliases,
            List<String> operations) {
        public RateCard {
            if (cardId == null || cardId.isBlank()) throw new IllegalArgumentException("cardId is required");
            if (model == null || model.isBlank()) throw new IllegalArgumentException("model is required");
            inputPerUnit = normalizeRate(inputPerUnit);
            outputPerUnit = normalizeRate(outputPerUnit);
            if (unitTokens <= 0) throw new IllegalArgumentException("unitTokens must be positive");
            currency = currency == null || currency.isBlank() ? "USD" : currency;
            source = source == null || source.isBlank() ? "caller-supplied" : source;
            verification = verification == null || verification.isBlank() ? "unverified" : verification;
            if (cacheReadPerUnit != null) cacheReadPerUnit = normalizeRate(cacheReadPerUnit);
            if (cacheWritePerUnit != null) cacheWritePerUnit = normalizeRate(cacheWritePerUnit);
            aliases = aliases == null ? List.of() : List.copyOf(aliases);
            operations = operations == null ? List.of() : List.copyOf(operations);
        }

        public RateCard(String cardId, String model, String inputPerUnit, String outputPerUnit) {
            this(cardId, model, inputPerUnit, outputPerUnit, 1000, "USD", null, null, null,
                    null, null, "caller-supplied", "unverified", false, List.of(), List.of());
        }
    }

    public record UsageBreakdown(
            long inputTokens,
            long outputTokens,
            long cacheReadTokens,
            long cacheWriteTokens,
            String inputBasis) {
        public UsageBreakdown {
            if (inputBasis == null) inputBasis = "exclusive";
        }
        public UsageBreakdown(long inputTokens, long outputTokens) {
            this(inputTokens, outputTokens, 0, 0, "exclusive");
        }
    }

    public record RateComponent(String component, long tokens, String ratePerUnit, long unitTokens) {}

    public record Assessment(
            String schemaVersion,
            String status,
            String model,
            String currency,
            String amount,
            String matchedModel,
            String rateCardId,
            String source,
            String verification,
            Map<String, Long> usage,
            String reason,
            String operation,
            String provider,
            String requestedModel,
            String rateCardDigest,
            String valuationTime,
            String effectiveFrom,
            String effectiveTo,
            String resolutionSource,
            List<RateComponent> rateComponents) {
        public Assessment(
                String schemaVersion,
                String status,
                String model,
                String currency,
                String amount,
                String matchedModel,
                String rateCardId,
                String source,
                String verification,
                Map<String, Long> usage,
                String reason,
                String operation) {
            this(schemaVersion, status, model, currency, amount, matchedModel, rateCardId, source,
                    verification, usage, reason, operation, null, model, null, null, null, null, null, List.of());
        }

        public Assessment {
            rateComponents = rateComponents == null ? List.of() : List.copyOf(rateComponents);
        }

        public String amountUsd() {
            return "USD".equals(currency) ? amount : null;
        }

        public Map<String, Object> toMap() {
            Map<String, Object> out = new java.util.LinkedHashMap<>();
            out.put("schemaVersion", schemaVersion);
            out.put("status", status);
            out.put("model", model);
            out.put("currency", currency);
            out.put("amount", amount);
            out.put("amountUsd", amountUsd());
            out.put("matchedModel", matchedModel);
            out.put("rateCardId", rateCardId);
            out.put("rateCardDigest", rateCardDigest);
            out.put("source", source);
            out.put("verification", verification);
            out.put("operation", operation);
            out.put("provider", provider);
            out.put("requestedModel", requestedModel == null ? model : requestedModel);
            out.put("valuationTime", valuationTime);
            out.put("effectiveFrom", effectiveFrom);
            out.put("effectiveTo", effectiveTo);
            out.put("resolutionSource", resolutionSource);
            out.put("rateComponents", rateComponents.stream().map(component -> {
                Map<String, Object> row = new java.util.LinkedHashMap<>();
                row.put("component", component.component());
                row.put("tokens", component.tokens());
                row.put("ratePerUnit", component.ratePerUnit());
                row.put("unitTokens", component.unitTokens());
                return row;
            }).toList());
            if (usage != null) out.put("usage", usage);
            if (reason != null) out.put("reason", reason);
            return out;
        }
    }

    private record Candidate(RateCard card, int priority, int specificity, String matchedModel, String resolutionSource) {}
    private record Resolution(String status, Candidate candidate, String matchedModel) {}

    private final Map<String, double[]> legacyPrices = new HashMap<>(DEFAULT_PRICES);
    private final Map<String, double[]> overrides = new HashMap<>();
    private final List<RateCard> rateCards;
    private final Set<String> warned = new HashSet<>();

    public PricingProvider() {
        this(null, List.of());
    }

    public PricingProvider(Map<String, double[]> overrides) {
        this(overrides, List.of());
    }

    public PricingProvider(Map<String, double[]> overrides, List<RateCard> rateCards) {
        this.rateCards = rateCards == null ? List.of() : List.copyOf(rateCards);
        if (overrides != null) {
            overrides.forEach((model, rates) -> {
                if (rates == null || rates.length != 2) throw new IllegalArgumentException("each price needs input and output rates");
                setPrice(model, rates[0], rates[1]);
            });
        }
    }

    public void setPrice(String model, double inputPer1k, double outputPer1k) {
        if (model == null || model.isBlank()) throw new IllegalArgumentException("model is required");
        normalizeRate(BigDecimal.valueOf(inputPer1k).toPlainString());
        normalizeRate(BigDecimal.valueOf(outputPer1k).toPlainString());
        overrides.put(model.trim(), new double[] {inputPer1k, outputPer1k});
    }

    /** Typed assessment. Unknown and ambiguous amounts are null, never zero. */
    public Assessment assess(String model, TokenUsage usage) {
        if (usage == null) return invalid(model, "invalid-usage", "chat");
        return assess(model, new UsageBreakdown(usage.promptTokens(), usage.completionTokens()), null, "chat", null, model);
    }

    public Assessment assess(String model, UsageBreakdown usage, String provider, String operation, String at) {
        return assess(model, usage, provider, operation, at, model);
    }

    public Assessment assess(String model, UsageBreakdown usage, String provider, String operation, String at, String requestedModel) {
        String op = operation == null || operation.isBlank() ? "chat" : operation.trim();
        String requested = requestedModel == null ? model : requestedModel;
        if (model == null || model.isBlank()) return invalid(model, "invalid-model", op, provider, requested, at);
        if (operation != null && operation.isBlank()) return invalid(model, "invalid-operation", op, provider, requested, at);
        if (usage == null || usage.inputTokens() < 0 || usage.outputTokens() < 0
                || usage.cacheReadTokens() < 0 || usage.cacheWriteTokens() < 0) {
            return invalid(model, "invalid-usage", op, provider, requested, at);
        }
        if (!"exclusive".equals(usage.inputBasis()) && !"inclusive".equals(usage.inputBasis())) {
            return invalid(model, "invalid-input-basis", op, provider, requested, at);
        }
        Resolution resolution = resolve(model.trim(), provider, op, at, false);
        if (!"resolved".equals(resolution.status()) || resolution.candidate() == null) {
            return new Assessment("1.0", resolution.status(), model.trim(), "USD", null,
                    resolution.matchedModel(), null, null, null, usageMap(usage, usage.inputTokens()),
                    "ambiguous".equals(resolution.status()) ? "ambiguous-rate-card" : "no-matching-rate-card", op,
                    provider, requested, null, at, null, null, null, List.of());
        }
        RateCard card = resolution.candidate().card();
        long uncached = "inclusive".equals(usage.inputBasis())
                ? usage.inputTokens() - usage.cacheReadTokens() - usage.cacheWriteTokens()
                : usage.inputTokens();
        if (uncached < 0) return invalid(model, "cache-counts-exceed-input", op, provider, requested, at);
        if ((card.effectiveFrom() != null || card.effectiveTo() != null) && at == null) {
            return unknown(model, card, resolution.matchedModel(), usage, uncached, "valuation-time-required", op, provider, requested, at, resolution.candidate().resolutionSource());
        }
        if (at != null && !withinPeriod(card, at)) {
            return unknown(model, card, resolution.matchedModel(), usage, uncached, "rate-card-outside-effective-period", op, provider, requested, at, resolution.candidate().resolutionSource());
        }
        if (usage.cacheReadTokens() > 0 && card.cacheReadPerUnit() == null) {
            return unknown(model, card, resolution.matchedModel(), usage, uncached, "cache-read-rate-missing", op, provider, requested, at, resolution.candidate().resolutionSource());
        }
        if (usage.cacheWriteTokens() > 0 && card.cacheWritePerUnit() == null) {
            return unknown(model, card, resolution.matchedModel(), usage, uncached, "cache-write-rate-missing", op, provider, requested, at, resolution.candidate().resolutionSource());
        }
        try {
            BigDecimal weighted = new BigDecimal(card.inputPerUnit()).multiply(BigDecimal.valueOf(uncached))
                    .add(new BigDecimal(card.cacheReadPerUnit() == null ? "0" : card.cacheReadPerUnit())
                            .multiply(BigDecimal.valueOf(usage.cacheReadTokens())))
                    .add(new BigDecimal(card.cacheWritePerUnit() == null ? "0" : card.cacheWritePerUnit())
                            .multiply(BigDecimal.valueOf(usage.cacheWriteTokens())))
                    .add(new BigDecimal(card.outputPerUnit()).multiply(BigDecimal.valueOf(usage.outputTokens())));
            BigDecimal amount = weighted.divide(BigDecimal.valueOf(card.unitTokens()), 12, RoundingMode.HALF_EVEN);
            if (card.explicitlyFree() && amount.signum() != 0) return invalid(model, "free-card-has-nonzero-rate", op, provider, requested, at);
            return new Assessment("1.0", card.explicitlyFree() ? "free" : "priced", model.trim(), card.currency(),
                    amount.toPlainString(), resolution.matchedModel(), card.cardId(), card.source(), card.verification(),
                    usageMap(usage, uncached), null, op, provider == null ? card.provider() : provider, requested,
                    rateCardDigest(card), at, card.effectiveFrom(), card.effectiveTo(), resolution.candidate().resolutionSource(),
                    rateComponents(card, usage, uncached));
        } catch (NumberFormatException | ArithmeticException ex) {
            return invalid(model, "invalid-rate", op, provider, requested, at);
        }
    }

    /** Historical numeric lookup, including valid dated-family prefix fallback. */
    public double[] rates(String model) {
        double[] exact = overrides.get(model);
        if (exact == null) exact = legacyPrices.get(model);
        if (exact != null) return exact.clone();
        String best = null;
        double[] found = null;
        for (Map.Entry<String, double[]> entry : legacyPrices.entrySet()) {
            if (model != null && model.startsWith(entry.getKey() + "-")
                    && validDatedSuffix(model.substring(entry.getKey().length() + 1))
                    && (best == null || entry.getKey().length() > best.length())) {
                best = entry.getKey();
                found = entry.getValue();
            }
        }
        for (Map.Entry<String, double[]> entry : overrides.entrySet()) {
            if (model != null && model.startsWith(entry.getKey() + "-")
                    && validDatedSuffix(model.substring(entry.getKey().length() + 1))
                    && (best == null || entry.getKey().length() > best.length())) {
                best = entry.getKey();
                found = entry.getValue();
            }
        }
        if (found != null) return found.clone();
        if (model != null && warned.add(model)) LOG.warning("no pricing for model '" + model + "'; legacy rates return zero");
        return new double[] {0.0, 0.0};
    }

    /** Historical numeric estimate; unknown models retain the zero fallback with a warning. */
    public double estimate(String model, TokenUsage usage) {
        double[] rate = rates(model);
        double cost = (usage.promptTokens() / 1000.0) * rate[0] + (usage.completionTokens() / 1000.0) * rate[1];
        return Math.round(cost * 1e8) / 1e8;
    }

    /** Rough token estimate (~4 chars/token) for providers without a tokenizer. */
    public static int estimateTokens(String text) {
        if (text == null || text.isEmpty()) return 0;
        return Math.max(1, text.length() / 4);
    }

    private Resolution resolve(String model, String provider, String operation, String at, boolean legacyDates) {
        List<Candidate> candidates = new ArrayList<>();
        overrides.forEach((key, rates) -> {
            if (model.equals(key) || ("mock".equals(key) && model.equals("mock-1"))
                    || (legacyDates && dated(model, key))) {
                RateCard card = new RateCard("override:" + key, key,
                        BigDecimal.valueOf(rates[0]).toPlainString(), BigDecimal.valueOf(rates[1]).toPlainString(),
                        1000, "USD", null, null, null, null, null, "caller-override", "caller-supplied",
                        rates[0] == 0.0 && rates[1] == 0.0, List.of(), List.of());
                candidates.add(new Candidate(card, 3, key.length(), key, "caller-override"));
            }
        });
        for (RateCard card : rateCards) {
            if (provider != null && card.provider() != null && !provider.equals(card.provider())) continue;
            if (!card.operations().isEmpty() && !card.operations().contains(operation)) continue;
            if ((card.effectiveFrom() != null || card.effectiveTo() != null) && at != null && !withinPeriod(card, at)) continue;
            if (model.equals(card.model()) || card.aliases().contains(model)) {
                candidates.add(new Candidate(card, 2, card.model().length(), card.model(), "rate-card"));
            }
        }
        for (Map.Entry<String, double[]> entry : legacyPrices.entrySet()) {
            String key = entry.getKey();
            if (model.equals(key) || ("mock".equals(key) && model.equals("mock-1"))
                    || (legacyDates && dated(model, key))) {
                boolean free = "mock".equals(key);
                RateCard card = new RateCard(free ? "explicit-free:mock" : "legacy:" + key, key,
                        BigDecimal.valueOf(entry.getValue()[0]).toPlainString(),
                        BigDecimal.valueOf(entry.getValue()[1]).toPlainString(), 1000, "USD", null, null, null, null, null,
                        free ? "explicit-mock-card" : "legacy-static-table", free ? "explicit-free" : "unverified", free,
                        free ? List.of("mock-1") : List.of(), List.of());
                candidates.add(new Candidate(card, 1, key.length(), key, "bundled-catalog"));
            }
        }
        if (candidates.isEmpty()) return new Resolution("unknown", null, null);
        candidates.sort((left, right) -> {
            int priority = Integer.compare(right.priority(), left.priority());
            return priority != 0 ? priority : Integer.compare(right.specificity(), left.specificity());
        });
        Candidate first = candidates.get(0);
        List<Candidate> tied = candidates.stream().filter(c -> c.priority() == first.priority()
                && c.specificity() == first.specificity()).toList();
        if (tied.stream().map(c -> c.card().cardId() + "|" + c.card().currency()).distinct().count() > 1) {
            return new Resolution("ambiguous", null, first.card().model());
        }
        return new Resolution("resolved", first, first.matchedModel());
    }

    private static Assessment invalid(String model, String reason, String operation) {
        return invalid(model, reason, operation, null, model, null);
    }

    private static Assessment invalid(
            String model, String reason, String operation, String provider, String requestedModel, String at) {
        return new Assessment("1.0", "invalid", model == null ? "" : model, "USD", null,
                null, null, null, null, null, reason, operation, provider,
                requestedModel == null ? model : requestedModel, null, at, null, null, null, List.of());
    }

    private static Assessment unknown(String model, RateCard card, String matched, UsageBreakdown usage,
            long uncached, String reason, String operation, String provider, String requestedModel,
            String at, String resolutionSource) {
        return new Assessment("1.0", "unknown", model.trim(), card.currency(), null, matched, card.cardId(),
                card.source(), card.verification(), usageMap(usage, uncached), reason, operation,
                provider == null ? card.provider() : provider, requestedModel, rateCardDigest(card), at,
                card.effectiveFrom(), card.effectiveTo(), resolutionSource, rateComponents(card, usage, uncached));
    }

    private static List<RateComponent> rateComponents(RateCard card, UsageBreakdown usage, long uncached) {
        return List.of(
                new RateComponent("uncached-input", uncached, card.inputPerUnit(), card.unitTokens()),
                new RateComponent("cache-read", usage.cacheReadTokens(), card.cacheReadPerUnit(), card.unitTokens()),
                new RateComponent("cache-write", usage.cacheWriteTokens(), card.cacheWritePerUnit(), card.unitTokens()),
                new RateComponent("output", usage.outputTokens(), card.outputPerUnit(), card.unitTokens()));
    }

    private static String rateCardDigest(RateCard card) {
        String[] values = new String[] {
                "gavio.rate-card.v1", card.cardId(), card.model(), normalizeRate(card.inputPerUnit()),
                normalizeRate(card.outputPerUnit()), Long.toString(card.unitTokens()), card.currency(),
                card.provider(), normalizeNullableRate(card.cacheReadPerUnit()), normalizeNullableRate(card.cacheWritePerUnit()),
                card.effectiveFrom(), card.effectiveTo(), card.source(), card.verification(),
                Boolean.toString(card.explicitlyFree())};
        StringBuilder canonical = new StringBuilder();
        for (String value : values) canonical.append(encodeDigestField(value));
        canonical.append(encodeDigestField(Integer.toString(card.aliases().size())));
        card.aliases().stream().sorted().forEach(value -> canonical.append(encodeDigestField(value)));
        canonical.append(encodeDigestField(Integer.toString(card.operations().size())));
        card.operations().stream().sorted().forEach(value -> canonical.append(encodeDigestField(value)));
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256").digest(canonical.toString().getBytes(StandardCharsets.UTF_8));
            return "sha256:" + java.util.HexFormat.of().formatHex(digest);
        } catch (NoSuchAlgorithmException ex) {
            throw new IllegalStateException("SHA-256 is unavailable", ex);
        }
    }

    private static String normalizeNullableRate(String value) {
        return value == null ? null : normalizeRate(value);
    }

    private static String encodeDigestField(String value) {
        if (value == null) return "-1:";
        return value.getBytes(StandardCharsets.UTF_8).length + ":" + value;
    }

    private static Map<String, Long> usageMap(UsageBreakdown usage, long uncached) {
        Map<String, Long> out = new java.util.LinkedHashMap<>();
        out.put("inputTokens", usage.inputTokens());
        out.put("uncachedInputTokens", uncached);
        out.put("cacheReadTokens", usage.cacheReadTokens());
        out.put("cacheWriteTokens", usage.cacheWriteTokens());
        out.put("outputTokens", usage.outputTokens());
        return out;
    }

    private static String normalizeRate(String rate) {
        if (rate == null) throw new IllegalArgumentException("rate must be finite and non-negative");
        try {
            BigDecimal value = new BigDecimal(rate.trim());
            if (value.signum() < 0) {
                throw new IllegalArgumentException("rate must be finite and non-negative");
            }
            return value.stripTrailingZeros().toPlainString();
        } catch (NumberFormatException ex) {
            throw new IllegalArgumentException("rate must be finite and non-negative", ex);
        }
    }

    private static boolean dated(String model, String base) {
        return model.startsWith(base + "-") && validDatedSuffix(model.substring(base.length() + 1));
    }

    private static boolean validDatedSuffix(String suffix) {
        try {
            return suffix.matches("\\d{4}-\\d{2}-\\d{2}") && LocalDate.parse(suffix) != null;
        } catch (DateTimeParseException ex) {
            return false;
        }
    }

    private static boolean withinPeriod(RateCard card, String at) {
        try {
            LocalDate date = LocalDate.parse(at.substring(0, 10));
            LocalDate from = card.effectiveFrom() == null ? null : LocalDate.parse(card.effectiveFrom());
            LocalDate to = card.effectiveTo() == null ? null : LocalDate.parse(card.effectiveTo());
            return (from == null || !date.isBefore(from)) && (to == null || date.isBefore(to));
        } catch (RuntimeException ex) {
            return false;
        }
    }
}
