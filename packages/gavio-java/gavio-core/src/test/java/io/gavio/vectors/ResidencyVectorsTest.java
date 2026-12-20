package io.gavio.vectors;

import static org.junit.jupiter.api.Assertions.assertEquals;

import io.gavio.json.Json;
import io.gavio.residency.ResidencyPolicy;
import io.gavio.types.EndpointRegion;
import io.gavio.types.ResidencyRequirement;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.DynamicTest;
import org.junit.jupiter.api.TestFactory;

/** Runs the shared request-level data residency matching vectors. */
class ResidencyVectorsTest {

    @SuppressWarnings("unchecked")
    private static List<Map<String, Object>> cases() throws IOException {
        Path dir = Path.of("").toAbsolutePath();
        while (dir != null) {
            Path file = dir.resolve("test-vectors/residency/residency.json");
            if (Files.exists(file)) {
                return (List<Map<String, Object>>) (Object) Json.parseObject(Files.readString(file)).get("cases");
            }
            dir = dir.getParent();
        }
        throw new IllegalStateException("could not locate test-vectors/residency/residency.json");
    }

    @SuppressWarnings("unchecked")
    private static List<EndpointRegion> endpoints(Object value) {
        List<EndpointRegion> regions = new ArrayList<>();
        for (Object item : (List<Object>) value) {
            Map<String, Object> endpoint = (Map<String, Object>) item;
            regions.add(new EndpointRegion((String) endpoint.get("id"), (String) endpoint.get("jurisdiction")));
        }
        return regions;
    }

    @TestFactory
    Iterable<DynamicTest> residencyVectors() throws IOException {
        List<DynamicTest> tests = new ArrayList<>();
        for (Map<String, Object> vector : cases()) {
            tests.add(DynamicTest.dynamicTest((String) vector.get("id"), () -> {
                ResidencyRequirement requested = ResidencyRequirement.parse(vector.get("requestedResidency"));
                ResidencyPolicy.Decision decision = ResidencyPolicy.evaluate(requested, endpoints(vector.get("endpointRegions")));
                Boolean allowed = decision == null ? null : decision.allowed();
                assertEquals(vector.get("allowed"), allowed);
            }));
        }
        return tests;
    }
}
