package io.gavio.inspector;

import io.gavio.Ids;
import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.Locale;
import java.util.Map;
import java.util.Objects;

/** Handle for one content-free application-side operation span. */
public final class InspectorOperationSpan {

    public enum Kind { TOOL, MEMORY, APPROVAL }
    public enum Status { RUNNING, OK, ERROR, BLOCKED, SKIPPED }

    /** Correlation and safe labels supplied when an operation begins. */
    public record Start(
            String rootRunId,
            Kind kind,
            String name,
            String traceId,
            String agentId,
            String sessionId,
            String toolCallId,
            String store) {
        public Start {
            if (rootRunId == null || rootRunId.isBlank()) {
                throw new IllegalArgumentException("rootRunId must not be empty");
            }
            Objects.requireNonNull(kind, "kind");
            if (name == null || name.isBlank()) {
                throw new IllegalArgumentException("operation name must not be empty");
            }
            for (String value : new String[] {traceId, agentId, sessionId, toolCallId, store}) {
                if (value != null && value.isBlank()) {
                    throw new IllegalArgumentException("optional operation identifiers must not be blank");
                }
            }
        }

        public Start(String rootRunId, Kind kind, String name) {
            this(rootRunId, kind, name, null, null, null, null, null);
        }
    }

    /** Typed outcome fields; no raw arguments, results, or content are accepted. */
    public record Finish(
            Status status,
            String errorType,
            Integer resultCount,
            Integer queryTokens,
            Boolean cacheHit,
            Double costUsd) {
        public Finish {
            if (status == null || status == Status.RUNNING) {
                throw new IllegalArgumentException("finish status must be ok, error, blocked, or skipped");
            }
            if (errorType != null && errorType.isBlank()) {
                throw new IllegalArgumentException("errorType must not be blank");
            }
            if (resultCount != null && resultCount < 0) {
                throw new IllegalArgumentException("resultCount must be non-negative");
            }
            if (queryTokens != null && queryTokens < 0) {
                throw new IllegalArgumentException("queryTokens must be non-negative");
            }
            if (costUsd != null && (!Double.isFinite(costUsd) || costUsd < 0)) {
                throw new IllegalArgumentException("costUsd must be finite and non-negative");
            }
        }

        public Finish(Status status) {
            this(status, null, null, null, null, null);
        }
    }

    private final AgentOperationBuffer buffer;
    private final long startedNanos = System.nanoTime();
    private final Map<String, Object> startRecord;
    private boolean finished;

    InspectorOperationSpan(Start start, AgentOperationBuffer buffer) {
        this.buffer = Objects.requireNonNull(buffer, "buffer");
        Map<String, Object> record = new LinkedHashMap<>();
        record.put("schemaVersion", "1.0");
        record.put("operationId", Ids.newTraceId());
        record.put("rootRunId", start.rootRunId());
        record.put("kind", start.kind().name().toLowerCase(Locale.ROOT));
        record.put("name", start.name());
        record.put("status", "running");
        record.put("startedAtUtc", Instant.now().toString());
        putIfPresent(record, "traceId", start.traceId());
        putIfPresent(record, "agentId", start.agentId());
        putIfPresent(record, "sessionId", start.sessionId());
        putIfPresent(record, "toolCallId", start.toolCallId());
        putIfPresent(record, "store", start.store());
        this.startRecord = Map.copyOf(record);
        buffer.begin(startRecord);
    }

    /** Record a terminal status and safe numeric metadata, returning a snapshot. */
    public synchronized Map<String, Object> finish(Finish finish) {
        if (finished) {
            throw new IllegalStateException("Inspector operation has already finished");
        }
        Objects.requireNonNull(finish, "finish");
        Map<String, Object> record = new LinkedHashMap<>(startRecord);
        record.put("status", finish.status().name().toLowerCase(Locale.ROOT));
        record.put("finishedAtUtc", Instant.now().toString());
        record.put("durationUs", Math.max(0, (System.nanoTime() - startedNanos) / 1000));
        putIfPresent(record, "errorType", finish.errorType());
        putIfPresent(record, "resultCount", finish.resultCount());
        putIfPresent(record, "queryTokens", finish.queryTokens());
        putIfPresent(record, "cacheHit", finish.cacheHit());
        putIfPresent(record, "costUsd", finish.costUsd());
        finished = true;
        buffer.finish(record);
        return Map.copyOf(record);
    }

    private static void putIfPresent(Map<String, Object> record, String key, Object value) {
        if (value != null) {
            record.put(key, value);
        }
    }
}
