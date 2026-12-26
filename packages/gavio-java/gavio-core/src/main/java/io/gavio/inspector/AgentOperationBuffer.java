package io.gavio.inspector;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Bounded in-memory storage for app-side tool, memory, and approval spans. */
public final class AgentOperationBuffer {

    public static final int DEFAULT_MAX_RUNS = 1000;
    public static final int DEFAULT_MAX_PER_RUN = 100;

    private final int maxRuns;
    private final int maxPerRun;
    private final LinkedHashMap<String, List<Map<String, Object>>> records = new LinkedHashMap<>();

    public AgentOperationBuffer() {
        this(DEFAULT_MAX_RUNS, DEFAULT_MAX_PER_RUN);
    }

    public AgentOperationBuffer(int maxRuns, int maxPerRun) {
        if (maxRuns < 1 || maxPerRun < 1) {
            throw new IllegalArgumentException("operation buffer limits must be positive");
        }
        this.maxRuns = maxRuns;
        this.maxPerRun = maxPerRun;
    }

    synchronized void begin(Map<String, Object> record) {
        String rootRunId = (String) record.get("rootRunId");
        List<Map<String, Object>> next = new ArrayList<>(records.getOrDefault(rootRunId, List.of()));
        next.add(Map.copyOf(record));
        if (next.size() > maxPerRun) {
            next = new ArrayList<>(next.subList(next.size() - maxPerRun, next.size()));
        }
        records.remove(rootRunId);
        records.put(rootRunId, next);
        while (records.size() > maxRuns) {
            records.remove(records.keySet().iterator().next());
        }
    }

    synchronized void finish(Map<String, Object> record) {
        String rootRunId = (String) record.get("rootRunId");
        List<Map<String, Object>> current = records.get(rootRunId);
        if (current == null) {
            begin(record);
            return;
        }
        List<Map<String, Object>> next = new ArrayList<>(current);
        String operationId = (String) record.get("operationId");
        for (int i = 0; i < next.size(); i++) {
            if (operationId.equals(next.get(i).get("operationId"))) {
                next.set(i, Map.copyOf(record));
                records.put(rootRunId, next);
                return;
            }
        }
        begin(record);
    }

    /** Return immutable record snapshots in start order. */
    public synchronized List<Map<String, Object>> get(String rootRunId) {
        List<Map<String, Object>> found = records.get(rootRunId);
        return found == null ? List.of() : found.stream().map(Map::copyOf).toList();
    }

    /** Recent run ids, newest first. */
    public synchronized List<String> rootRunIds() {
        List<String> ids = new ArrayList<>(records.keySet());
        java.util.Collections.reverse(ids);
        return List.copyOf(ids);
    }
}
