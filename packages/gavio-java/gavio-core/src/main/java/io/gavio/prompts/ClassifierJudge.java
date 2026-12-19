package io.gavio.prompts;

import io.gavio.json.CanonicalJson;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.HexFormat;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionException;
import java.util.concurrent.ExecutionException;

/** Ordered classifier adapters with batching, unavailable-backend fallback, and confidence escalation. */
public final class ClassifierJudge {

    public static final String CLASSIFIER_JUDGE_CACHE_KEY_SCHEMA_VERSION = "gavio.classifier-judge-cache-key.v1";

    private final List<ClassifierJudgeAdapter> adapters;
    private final ClassifierJudgeCache cache;
    private final ClassifierJudgeAuditSink auditSink;

    public ClassifierJudge(List<? extends ClassifierJudgeAdapter> adapters) {
        this(adapters, new InMemoryClassifierJudgeCache(), null);
    }

    public ClassifierJudge(
            List<? extends ClassifierJudgeAdapter> adapters,
            ClassifierJudgeCache cache) {
        this(adapters, cache, null);
    }

    public ClassifierJudge(
            List<? extends ClassifierJudgeAdapter> adapters,
            ClassifierJudgeCache cache,
            ClassifierJudgeAuditSink auditSink) {
        this.adapters = adapters == null ? List.of() : List.copyOf(adapters);
        this.cache = cache == null ? new InMemoryClassifierJudgeCache() : cache;
        this.auditSink = auditSink;
        validateAdapterNames(this.adapters);
    }

    public ClassifierJudge(JudgeAdapter primary, List<JudgeAdapter> fallbacks) {
        this(primary, fallbacks, null);
    }

    public ClassifierJudge(
            JudgeAdapter primary, List<JudgeAdapter> fallbacks, ClassifierJudgeAuditSink auditSink) {
        List<ClassifierJudgeAdapter> ordered = new ArrayList<>();
        if (primary != null) {
            ordered.add(primary);
        }
        if (fallbacks != null) {
            ordered.addAll(fallbacks);
        }
        this.adapters = List.copyOf(ordered);
        this.cache = new InMemoryClassifierJudgeCache();
        this.auditSink = auditSink;
        validateAdapterNames(this.adapters);
    }

    public CompletableFuture<ClassifierJudgeResult> evaluate(
            JudgeRequest request, ClassifierJudgeConfig config) {
        return evaluateBatch(List.of(request), List.of(config)).thenApply(results -> results.get(0));
    }

    /** Run a rubric's labeled calibration set through this judge's adapters. */
    public CompletableFuture<ClassifierRubricCalibrationReport> calibrate(ClassifierRubric rubric) {
        List<JudgeRequest> requests = new ArrayList<>();
        List<ClassifierJudgeConfig> configs = new ArrayList<>();
        ClassifierJudgeConfig config = rubric.judgeConfig();
        for (ClassifierRubricCalibrationCase calibrationCase : rubric.calibrationSet().cases()) {
            requests.add(new JudgeRequest(
                    calibrationCase.id(),
                    rubric.id(),
                    rubric.version(),
                    calibrationCase.messages(),
                    rubric.criteria(),
                    calibrationCase.response()));
            configs.add(config);
        }
        return evaluateBatch(requests, configs).thenApply(results -> {
            List<ClassifierRubricCalibrationCaseResult> cases = new ArrayList<>();
            for (int index = 0; index < results.size(); index++) {
                ClassifierRubricCalibrationCase calibrationCase = rubric.calibrationSet().cases().get(index);
                ClassifierJudgeResult result = results.get(index);
                cases.add(new ClassifierRubricCalibrationCaseResult(
                        calibrationCase.id(),
                        calibrationCase.expectedLabel(),
                        result.label(),
                        result.confidence(),
                        result.availability(),
                        "available".equals(result.availability())
                                && calibrationCase.expectedLabel().equals(result.label())
                                && !result.flags().contains("low_confidence"),
                        result.flags()));
            }
            return new ClassifierRubricCalibrationReport(
                    rubric.id(),
                    rubric.version(),
                    rubric.calibrationSet().id(),
                    rubric.calibrationSet().version(),
                    cases);
        });
    }

    public void clearCache() {
        cache.clear();
    }

    /** Evaluate suite classifier cases together, using one call for each batch-capable adapter tier. */
    public CompletableFuture<List<ClassifierJudgeResult>> evaluateBatch(
            List<JudgeRequest> requests, List<ClassifierJudgeConfig> configs) {
        if (requests.size() != configs.size()) {
            return CompletableFuture.failedFuture(
                    new IllegalArgumentException("classifier batch requests and configs must have the same length"));
        }
        Set<String> caseIds = new HashSet<>();
        for (JudgeRequest request : requests) {
            if (!caseIds.add(request.caseId())) {
                return CompletableFuture.failedFuture(
                        new IllegalArgumentException("classifier batch request case IDs must be unique"));
            }
        }
        if (requests.isEmpty()) {
            return CompletableFuture.completedFuture(List.of());
        }
        List<JudgeState> states = new ArrayList<>();
        for (int i = 0; i < requests.size(); i++) {
            JudgeRequest request = requests.get(i);
            ClassifierJudgeConfig config = configs.get(i);
            String cacheKey = cacheKey(request, config);
            ClassifierJudgeResult cached = cache.get(cacheKey).orElse(null);
            states.add(new JudgeState(request, config, cacheKey, cached));
        }
        return evaluateAdapter(0, states).thenCompose(ignored -> {
            List<ClassifierJudgeResult> results = states.stream().map(JudgeState::finish).toList();
            for (int index = 0; index < states.size(); index++) {
                ClassifierJudgeResult result = results.get(index);
                if (cacheable(result)) {
                    cache.put(states.get(index).cacheKey, result);
                }
            }
            return recordAuditEntries(states, results).thenApply(nothing -> results);
        });
    }

    private CompletableFuture<Void> recordAuditEntries(
            List<JudgeState> states, List<ClassifierJudgeResult> results) {
        if (auditSink == null) {
            return CompletableFuture.completedFuture(null);
        }
        CompletableFuture<Void> writes = CompletableFuture.completedFuture(null);
        for (int index = 0; index < states.size(); index++) {
            JudgeState state = states.get(index);
            ClassifierJudgeResult result = results.get(index);
            ClassifierJudgeAuditEntry entry = new ClassifierJudgeAuditEntry(
                    state.request.caseId(),
                    state.config.rubricId(),
                    state.config.rubricVersion(),
                    CanonicalJson.sha256Hex(state.request.toMap()),
                    CanonicalJson.sha256Hex(result.toMap()),
                    result);
            writes = writes.thenCompose(ignored -> {
                try {
                    CompletableFuture<Void> write = auditSink.recordJudgeVerdict(entry);
                    return write == null
                            ? CompletableFuture.failedFuture(
                                    new IllegalStateException("judge audit sink returned a null future"))
                            : write;
                } catch (Throwable error) {
                    return CompletableFuture.failedFuture(error);
                }
            });
        }
        return writes;
    }

    private CompletableFuture<Void> evaluateAdapter(int index, List<JudgeState> states) {
        List<JudgeState> pending = states.stream().filter(state -> state.result == null).toList();
        if (pending.isEmpty() || index >= adapters.size()) {
            return CompletableFuture.completedFuture(null);
        }
        ClassifierJudgeAdapter adapter = adapters.get(index);
        if (adapter instanceof BatchJudgeAdapter batchAdapter) {
            pending.forEach(state -> state.attempts++);
            CompletableFuture<ClassifierJudgeBatchResponse> call;
            try {
                call = batchAdapter.judgeBatch(pending.stream().map(state -> state.request).toList());
            } catch (Throwable error) {
                return handleBatchFailure(error, index, pending, states);
            }
            if (call == null) {
                return CompletableFuture.failedFuture(new IllegalStateException("judge adapter returned a null future"));
            }
            return call.handle((response, error) -> new BatchOutcome(response, error)).thenCompose(outcome -> {
                if (outcome.error() != null) {
                    return handleBatchFailure(unwrap(outcome.error()), index, pending, states);
                }
                Map<String, ClassifierJudgeResponse> byCase;
                try {
                    byCase = responseMap(outcome.response(), pending);
                } catch (IllegalArgumentException error) {
                    pending.forEach(state -> state.hadUnavailable = true);
                    return evaluateAdapter(index + 1, states);
                }
                for (JudgeState state : pending) {
                    state.apply(byCase.get(state.request.caseId()), adapter.name());
                }
                return evaluateAdapter(index + 1, states);
            });
        }
        if (adapter instanceof JudgeAdapter singleAdapter) {
            return evaluateSingleAdapter(singleAdapter, pending, 0).thenCompose(ignored -> evaluateAdapter(index + 1, states));
        }
        return CompletableFuture.failedFuture(new IllegalArgumentException("unsupported classifier judge adapter"));
    }

    private CompletableFuture<Void> handleBatchFailure(
            Throwable error, int index, List<JudgeState> pending, List<JudgeState> states) {
        Throwable cause = unwrap(error);
        if (!(cause instanceof JudgeUnavailableException)) {
            return CompletableFuture.failedFuture(cause);
        }
        pending.forEach(state -> state.hadUnavailable = true);
        return evaluateAdapter(index + 1, states);
    }

    private CompletableFuture<Void> evaluateSingleAdapter(
            JudgeAdapter adapter, List<JudgeState> pending, int position) {
        if (position >= pending.size()) {
            return CompletableFuture.completedFuture(null);
        }
        JudgeState state = pending.get(position);
        state.attempts++;
        CompletableFuture<ClassifierJudgeResponse> call;
        try {
            call = adapter.judge(state.request);
        } catch (Throwable error) {
            return handleSingleFailure(error, adapter, state, pending, position);
        }
        if (call == null) {
            return CompletableFuture.failedFuture(new IllegalStateException("judge adapter returned a null future"));
        }
        return call.handle((response, error) -> new SingleOutcome(response, error)).thenCompose(outcome -> {
            if (outcome.error() != null) {
                return handleSingleFailure(unwrap(outcome.error()), adapter, state, pending, position);
            }
            if (outcome.response() == null) {
                return CompletableFuture.failedFuture(new IllegalStateException("judge adapter returned null"));
            }
            state.apply(outcome.response(), adapter.name());
            return evaluateSingleAdapter(adapter, pending, position + 1);
        });
    }

    private CompletableFuture<Void> handleSingleFailure(
            Throwable error, JudgeAdapter adapter, JudgeState state, List<JudgeState> pending, int position) {
        Throwable cause = unwrap(error);
        if (!(cause instanceof JudgeUnavailableException)) {
            return CompletableFuture.failedFuture(cause);
        }
        state.hadUnavailable = true;
        return evaluateSingleAdapter(adapter, pending, position + 1);
    }

    private static Map<String, ClassifierJudgeResponse> responseMap(
            ClassifierJudgeBatchResponse response, List<JudgeState> pending) {
        if (response == null) {
            throw new IllegalArgumentException("classifier batch response is required");
        }
        Set<String> expected = new HashSet<>();
        pending.forEach(state -> expected.add(state.request.caseId()));
        Map<String, ClassifierJudgeResponse> byCase = new HashMap<>();
        for (ClassifierJudgeBatchResult result : response.results()) {
            if (!expected.contains(result.caseId()) || byCase.putIfAbsent(result.caseId(), result.response()) != null) {
                throw new IllegalArgumentException("classifier batch response case IDs do not match requests");
            }
        }
        if (!byCase.keySet().equals(expected)) {
            throw new IllegalArgumentException("classifier batch response case IDs do not match requests");
        }
        return byCase;
    }

    private static Throwable unwrap(Throwable error) {
        Throwable current = error;
        while ((current instanceof CompletionException || current instanceof ExecutionException)
                && current.getCause() != null) {
            current = current.getCause();
        }
        return current;
    }

    private static void validateAdapterNames(List<ClassifierJudgeAdapter> adapters) {
        for (ClassifierJudgeAdapter adapter : adapters) {
            if (adapter.name() == null || adapter.name().isBlank()) {
                throw new IllegalArgumentException("judge adapters require a non-empty name");
            }
            if (!(adapter instanceof JudgeAdapter) && !(adapter instanceof BatchJudgeAdapter)) {
                throw new IllegalArgumentException("judge adapters require judge or judgeBatch");
            }
        }
    }

    private String cacheKey(JudgeRequest request, ClassifierJudgeConfig config) {
        String rubricVersion = config.rubricVersion() == null
                ? "criteria-sha256:" + sha256(config.criteria())
                : config.rubricVersion();
        Map<String, Object> policy = new LinkedHashMap<>();
        policy.put("confidenceThreshold", config.confidenceThreshold());
        policy.put("onLowConfidence", config.onLowConfidence());
        policy.put("onUnavailable", config.onUnavailable());
        policy.put("onEscalationExhausted", config.onEscalationExhausted());
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("schemaVersion", CLASSIFIER_JUDGE_CACHE_KEY_SCHEMA_VERSION);
        payload.put("adapterNames", adapters.stream().map(ClassifierJudgeAdapter::name).toList());
        payload.put("adapterModes", adapters.stream()
                .map(adapter -> adapter instanceof BatchJudgeAdapter ? "batch" : "single")
                .toList());
        payload.put("caseId", request.caseId());
        payload.put("templateId", request.templateId());
        payload.put("templateVersion", request.templateVersion());
        payload.put("messages", request.messages().stream().map(io.gavio.types.Message::toMap).toList());
        payload.put("response", request.response());
        payload.put("criteria", request.criteria());
        payload.put("rubricCriteria", config.criteria());
        payload.put("rubricVersion", rubricVersion);
        payload.put("policy", policy);
        return "sha256:" + CanonicalJson.sha256Hex(payload);
    }

    private static boolean cacheable(ClassifierJudgeResult result) {
        return "available".equals(result.availability()) && !result.flags().contains("judge_unavailable");
    }

    private static String sha256(String value) {
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256").digest(value.getBytes(StandardCharsets.UTF_8));
            return HexFormat.of().formatHex(digest);
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException("SHA-256 unavailable", e);
        }
    }

    private record BatchOutcome(ClassifierJudgeBatchResponse response, Throwable error) {}

    private record SingleOutcome(ClassifierJudgeResponse response, Throwable error) {}

    private static final class JudgeState {
        private final JudgeRequest request;
        private final ClassifierJudgeConfig config;
        private final String cacheKey;
        private int attempts;
        private boolean escalated;
        private boolean hadUnavailable;
        private ClassifierJudgeResponse lastResponse;
        private String lastAdapter;
        private ClassifierJudgeResult result;

        private JudgeState(
                JudgeRequest request,
                ClassifierJudgeConfig config,
                String cacheKey,
                ClassifierJudgeResult cached) {
            this.request = request;
            this.config = config;
            this.cacheKey = cacheKey;
            this.result = cached;
        }

        private void apply(ClassifierJudgeResponse response, String adapter) {
            lastResponse = response;
            lastAdapter = adapter;
            if (response.confidence() >= config.confidenceThreshold()) {
                result = new ClassifierJudgeResult(
                        response.label(),
                        response.confidence(),
                        config.confidenceThreshold(),
                        escalated ? "escalate" : response.label(),
                        "available",
                        "pass".equals(response.label()),
                        attempts,
                        adapter,
                        escalated,
                        hadUnavailable ? List.of("judge_unavailable") : List.of());
            } else if (!"escalate".equals(config.onLowConfidence())) {
                result = lowConfidence(
                        response, config, config.onLowConfidence(), attempts, adapter, escalated, hadUnavailable);
            } else {
                escalated = true;
            }
        }

        private ClassifierJudgeResult finish() {
            if (result != null) {
                return result;
            }
            if (lastResponse != null) {
                return lowConfidence(
                        lastResponse,
                        config,
                        config.onEscalationExhausted(),
                        attempts,
                        lastAdapter,
                        escalated,
                        hadUnavailable);
            }
            String action = config.onUnavailable();
            return new ClassifierJudgeResult(
                    null,
                    null,
                    config.confidenceThreshold(),
                    action,
                    "unavailable",
                    "pass_with_flag".equals(action),
                    attempts,
                    null,
                    escalated,
                    List.of("judge_unavailable"));
        }
    }

    private static ClassifierJudgeResult lowConfidence(
            ClassifierJudgeResponse response,
            ClassifierJudgeConfig config,
            String action,
            int attempts,
            String adapter,
            boolean escalated,
            boolean hadUnavailable) {
        return new ClassifierJudgeResult(
                response.label(),
                response.confidence(),
                config.confidenceThreshold(),
                action,
                "available",
                "pass_with_flag".equals(action),
                attempts,
                adapter,
                escalated,
                hadUnavailable ? List.of("low_confidence", "judge_unavailable") : List.of("low_confidence"));
    }
}
