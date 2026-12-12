package io.gavio.prompts;

import java.util.Optional;

/** Cache classifier verdict metadata under opaque, content-derived keys. */
public interface ClassifierJudgeCache {

    Optional<ClassifierJudgeResult> get(String key);

    void put(String key, ClassifierJudgeResult result);

    void clear();
}
