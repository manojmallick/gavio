package io.gavio.providers.anthropic;

import static org.junit.jupiter.api.Assertions.assertEquals;

import java.util.Map;
import org.junit.jupiter.api.Test;

class AnthropicAccountingTest {

    @Test
    void preservesCacheReadAndWriteCountsSeparately() {
        Map<String, Object> response = Map.of(
                "usage", Map.of(
                        "input_tokens", 10,
                        "output_tokens", 5,
                        "cache_creation_input_tokens", 1000,
                        "cache_read_input_tokens", 2000));
        assertEquals(Map.of(
                "inputTokens", 10,
                "outputTokens", 5,
                "cacheReadTokens", 2000,
                "cacheWriteTokens", 1000,
                "inputBasis", "exclusive"), AnthropicAdapter.usageBreakdownFromResponse(response));
    }
}
