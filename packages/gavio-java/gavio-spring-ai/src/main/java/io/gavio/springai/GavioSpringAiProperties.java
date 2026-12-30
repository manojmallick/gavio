package io.gavio.springai;

import io.gavio.types.EndpointRegion;
import io.gavio.types.ResidencyRequirement;
import java.util.ArrayList;
import java.util.List;
import org.springframework.boot.context.properties.ConfigurationProperties;

/** Configuration for the optional Spring AI model bridge. */
@ConfigurationProperties(prefix = "gavio.spring-ai")
public class GavioSpringAiProperties {

    private String delegateBeanName;
    private String model = "spring-ai";
    private String providerName = "mock";
    private String residencyJurisdiction;
    private List<String> residencyRegions = new ArrayList<>();
    private List<Endpoint> endpointRegions = new ArrayList<>();
    private final Governance governance = new Governance();

    public String getDelegateBeanName() {
        return delegateBeanName;
    }

    public void setDelegateBeanName(String delegateBeanName) {
        this.delegateBeanName = delegateBeanName;
    }

    public String getModel() {
        return model;
    }

    public void setModel(String model) {
        this.model = model;
    }

    public String getProviderName() {
        return providerName;
    }

    public void setProviderName(String providerName) {
        this.providerName = providerName;
    }

    public String getResidencyJurisdiction() {
        return residencyJurisdiction;
    }

    public void setResidencyJurisdiction(String residencyJurisdiction) {
        this.residencyJurisdiction = residencyJurisdiction;
    }

    public List<String> getResidencyRegions() {
        return residencyRegions;
    }

    public void setResidencyRegions(List<String> residencyRegions) {
        this.residencyRegions = residencyRegions == null ? new ArrayList<>() : new ArrayList<>(residencyRegions);
    }

    public List<Endpoint> getEndpointRegions() {
        return endpointRegions;
    }

    public void setEndpointRegions(List<Endpoint> endpointRegions) {
        this.endpointRegions = endpointRegions == null ? new ArrayList<>() : new ArrayList<>(endpointRegions);
    }

    public Governance getGovernance() {
        return governance;
    }

    public ResidencyRequirement residencyRequirement() {
        if (residencyJurisdiction != null && !residencyJurisdiction.isBlank()) {
            if ("eu".equalsIgnoreCase(residencyJurisdiction.trim())) {
                return ResidencyRequirement.eu();
            }
            throw new IllegalArgumentException("gavio.spring-ai.residency-jurisdiction only supports 'eu'");
        }
        return residencyRegions.isEmpty() ? null : ResidencyRequirement.regions(residencyRegions);
    }

    public List<EndpointRegion> configuredEndpointRegions() {
        return endpointRegions.stream().map(Endpoint::toEndpointRegion).toList();
    }

    /** One endpoint region declared for the wrapped Spring AI provider. */
    public static class Endpoint {
        private String id;
        private String jurisdiction;

        public String getId() {
            return id;
        }

        public void setId(String id) {
            this.id = id;
        }

        public String getJurisdiction() {
            return jurisdiction;
        }

        public void setJurisdiction(String jurisdiction) {
            this.jurisdiction = jurisdiction;
        }

        public EndpointRegion toEndpointRegion() {
            return new EndpointRegion(id, jurisdiction);
        }
    }

    /** Governance defaults remain opt-in for application compatibility. */
    public static class Governance {
        private boolean piiEnabled;
        private boolean auditEnabled;

        public boolean isPiiEnabled() {
            return piiEnabled;
        }

        public void setPiiEnabled(boolean piiEnabled) {
            this.piiEnabled = piiEnabled;
        }

        public boolean isAuditEnabled() {
            return auditEnabled;
        }

        public void setAuditEnabled(boolean auditEnabled) {
            this.auditEnabled = auditEnabled;
        }
    }
}
