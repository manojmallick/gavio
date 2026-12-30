package io.gavio.springai;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

import io.gavio.types.EndpointRegion;
import io.gavio.types.ResidencyRequirement;
import java.util.List;
import org.junit.jupiter.api.Test;

class GavioSpringAiPropertiesTest {

    @Test
    void buildsEuResidencyAndEndpointDeclarations() {
        GavioSpringAiProperties properties = new GavioSpringAiProperties();
        GavioSpringAiProperties.Endpoint endpoint = new GavioSpringAiProperties.Endpoint();
        endpoint.setId("eu-west-1");
        endpoint.setJurisdiction("eu");
        properties.setResidencyJurisdiction("EU");
        properties.setEndpointRegions(List.of(endpoint));

        assertEquals(ResidencyRequirement.eu(), properties.residencyRequirement());
        assertEquals(List.of(new EndpointRegion("eu-west-1", "eu")), properties.configuredEndpointRegions());
    }

    @Test
    void rejectsUnsupportedResidencyJurisdiction() {
        GavioSpringAiProperties properties = new GavioSpringAiProperties();
        properties.setResidencyJurisdiction("us");

        assertThrows(IllegalArgumentException.class, properties::residencyRequirement);
    }
}
