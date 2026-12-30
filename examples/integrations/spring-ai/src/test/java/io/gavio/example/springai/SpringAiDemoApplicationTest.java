package io.gavio.example.springai;

import static org.junit.jupiter.api.Assertions.assertDoesNotThrow;

import org.junit.jupiter.api.Test;

class SpringAiDemoApplicationTest {

    @Test
    void runsPiiAuditAndResidencyChecksWithTheLocalProvider() {
        assertDoesNotThrow(() -> SpringAiDemoApplication.main(new String[0]));
    }
}
