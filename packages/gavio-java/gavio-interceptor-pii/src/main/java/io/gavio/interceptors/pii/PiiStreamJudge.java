package io.gavio.interceptors.pii;

import io.gavio.GavioException.PiiBlockedException;
import io.gavio.GavioResponse;
import io.gavio.interceptors.InterceptorContext;
import io.gavio.interceptors.StreamDecision;
import io.gavio.interceptors.StreamJudgeContext;
import io.gavio.interceptors.StreamingInterceptor;
import io.gavio.interceptors.pii.scanners.IbanScanner;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.CompletableFuture;

/** Incremental PII judge for streamed provider output (F-REL-10). */
public final class PiiStreamJudge implements StreamingInterceptor {

    private final List<PiiScanner> scanners;
    private final int maxCandidateLength;
    private final String language;
    private final String locale;

    public PiiStreamJudge() {
        this(List.of(new IbanScanner()), 64, "en", "NL");
    }

    public PiiStreamJudge(List<PiiScanner> scanners, int maxCandidateLength) {
        this(scanners, maxCandidateLength, "en", "NL");
    }

    public PiiStreamJudge(
            List<PiiScanner> scanners, int maxCandidateLength, String language, String locale) {
        if (maxCandidateLength < 1) {
            throw new IllegalArgumentException("maxCandidateLength must be positive");
        }
        this.scanners = scanners == null ? List.of(new IbanScanner()) : List.copyOf(scanners);
        this.maxCandidateLength = maxCandidateLength;
        this.language = language;
        this.locale = locale;
    }

    @Override
    public String name() {
        return "pii_stream_judge";
    }

    @Override
    public CompletableFuture<StreamDecision> onStreamChunk(
            String chunk, StreamJudgeContext stream, InterceptorContext ctx) {
        JudgeState state = (JudgeState) stream.state().computeIfAbsent(
                name(), ignored -> new JudgeState(new ScanContext(language, locale)));
        String candidate = state.pending + chunk;
        int baseOffset = state.inputLength - state.pending.length();
        state.inputLength += chunk.length();
        List<PiiMatch> matches = scan(candidate, state.scanContext);
        List<PiiMatch> newMatches = new ArrayList<>();
        for (PiiMatch match : matches) {
            String key = match.entityType() + ":" + (baseOffset + match.start()) + ":" + match.length();
            if (state.seenMatches.add(key)) {
                newMatches.add(match);
            }
        }

        if (!newMatches.isEmpty()) {
            List<String> detectedTypes = newMatches.stream().map(PiiMatch::entityType).toList();
            state.detectedTypes.addAll(detectedTypes);
            if (state.firstChunkIndex == null) {
                state.firstChunkIndex = stream.chunkIndex();
            }
            ctx.state().put(name() + ":decision", Map.of(
                    "action", ctx.dryRun() ? "would_block" : "block",
                    "entityTypes", List.copyOf(new LinkedHashSet<>(state.detectedTypes)),
                    "detectedTypes", List.copyOf(state.detectedTypes),
                    "chunkIndex", state.firstChunkIndex));
            ctx.recordPii(detectedTypes);
            ctx.guardrailOutcome(ctx.dryRun() ? "warn" : "FAIL");
            if (!ctx.dryRun()) {
                state.pending = "";
                List<String> entityTypes = List.copyOf(new LinkedHashSet<>(detectedTypes));
                PiiMatch first = newMatches.get(0);
                return CompletableFuture.completedFuture(StreamDecision.stop(
                        candidate.substring(0, first.start()), new PiiBlockedException(entityTypes)));
            }
        }

        if (stream.finalChunk()) {
            state.pending = "";
            return CompletableFuture.completedFuture(StreamDecision.pass(candidate));
        }
        int safeEnd = Math.max(0, candidate.length() - maxCandidateLength);
        state.pending = candidate.substring(safeEnd);
        return CompletableFuture.completedFuture(StreamDecision.pass(candidate.substring(0, safeEnd)));
    }

    @Override
    public CompletableFuture<GavioResponse> after(GavioResponse response, InterceptorContext ctx) {
        if (!Boolean.TRUE.equals(ctx.state().get("gavio:streaming"))) {
            return CompletableFuture.completedFuture(response);
        }
        Map<String, Object> stored = readStoredDecision(ctx.state().get(name() + ":decision"));
        List<PiiMatch> matches = scan(response.content(), new ScanContext(language, locale));
        List<String> finalTypes = matches.stream().map(PiiMatch::entityType).toList();
        List<String> providerTypes = stored == null
                ? List.of()
                : stringList(stored.get("detectedTypes"));
        List<String> detectedTypes = mergeDetectedTypes(providerTypes, finalTypes);
        if (detectedTypes.isEmpty()) {
            return CompletableFuture.completedFuture(response);
        }

        List<String> additionalTypes = detectedTypes.subList(
                Math.min(providerTypes.size(), detectedTypes.size()), detectedTypes.size());
        if (!additionalTypes.isEmpty()) {
            ctx.recordPii(additionalTypes);
        }
        ctx.guardrailOutcome(ctx.dryRun() ? "warn" : "FAIL");
        Map<String, Object> finalDecision = Map.of(
                "action", ctx.dryRun() ? "would_block" : "block",
                "entityTypes", List.copyOf(new LinkedHashSet<>(finalTypes)),
                "stage", "final");
        ctx.inspect(name(), stored == null
                ? finalDecision
                : Map.of("stream", stored, "final", finalDecision));
        if (!matches.isEmpty() && !ctx.dryRun()) {
            return CompletableFuture.failedFuture(
                    new PiiBlockedException(List.copyOf(new LinkedHashSet<>(finalTypes))));
        }
        return CompletableFuture.completedFuture(response);
    }

    private List<PiiMatch> scan(String text, ScanContext scanContext) {
        List<PiiMatch> matches = new ArrayList<>();
        scanners.stream().sorted(Comparator.comparingInt(PiiScanner::tier))
                .forEach(scanner -> matches.addAll(scanner.scan(text, scanContext)));
        matches.sort(Comparator.comparingInt(PiiMatch::start)
                .thenComparing(Comparator.comparingInt(PiiMatch::length).reversed())
                .thenComparing(Comparator.comparingDouble(PiiMatch::confidence).reversed()));
        return matches;
    }

    private static Map<String, Object> readStoredDecision(Object value) {
        if (!(value instanceof Map<?, ?> map) || !(map.get("detectedTypes") instanceof List<?>)) {
            return null;
        }
        Map<String, Object> decision = new LinkedHashMap<>();
        map.forEach((key, item) -> {
            if (key instanceof String text) {
                decision.put(text, item);
            }
        });
        return decision;
    }

    private static List<String> stringList(Object value) {
        if (!(value instanceof List<?> values)) {
            return List.of();
        }
        return values.stream().filter(String.class::isInstance).map(String.class::cast).toList();
    }

    private static List<String> mergeDetectedTypes(List<String> providerTypes, List<String> finalTypes) {
        List<String> merged = new ArrayList<>(providerTypes);
        Map<String, Integer> counts = new LinkedHashMap<>();
        for (String type : merged) {
            counts.merge(type, 1, Integer::sum);
        }
        Map<String, Integer> finalCounts = new LinkedHashMap<>();
        for (String type : finalTypes) {
            finalCounts.merge(type, 1, Integer::sum);
        }
        for (Map.Entry<String, Integer> entry : finalCounts.entrySet()) {
            while (counts.getOrDefault(entry.getKey(), 0) < entry.getValue()) {
                merged.add(entry.getKey());
                counts.merge(entry.getKey(), 1, Integer::sum);
            }
        }
        return merged;
    }

    private static final class JudgeState {
        final ScanContext scanContext;
        final Set<String> seenMatches = new HashSet<>();
        final List<String> detectedTypes = new ArrayList<>();
        String pending = "";
        int inputLength;
        Integer firstChunkIndex;

        JudgeState(ScanContext scanContext) {
            this.scanContext = scanContext;
        }
    }
}
