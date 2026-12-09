package io.gavio.prompts;

import java.util.LinkedHashMap;
import java.util.Optional;

/** LRU cache containing opaque hashes and judge result metadata only. */
public final class InMemoryClassifierJudgeCache implements ClassifierJudgeCache {

    private final int maxEntries;
    private final LinkedHashMap<String, ClassifierJudgeResult> entries = new LinkedHashMap<>(16, 0.75f, true);

    public InMemoryClassifierJudgeCache() {
        // Zero means no entry limit; callers can opt into bounded LRU eviction below.
        this.maxEntries = 0;
    }

    public InMemoryClassifierJudgeCache(int maxEntries) {
        if (maxEntries < 1) {
            throw new IllegalArgumentException("maxEntries must be a positive integer");
        }
        this.maxEntries = maxEntries;
    }

    @Override
    public synchronized Optional<ClassifierJudgeResult> get(String key) {
        return Optional.ofNullable(entries.get(key));
    }

    @Override
    public synchronized void put(String key, ClassifierJudgeResult result) {
        if (key == null || key.isBlank() || result == null) {
            throw new IllegalArgumentException("cache key and judge result are required");
        }
        entries.put(key, result);
        while (maxEntries > 0 && entries.size() > maxEntries) {
            String eldest = entries.keySet().iterator().next();
            entries.remove(eldest);
        }
    }

    @Override
    public synchronized void clear() {
        entries.clear();
    }

    public synchronized int size() {
        return entries.size();
    }
}
