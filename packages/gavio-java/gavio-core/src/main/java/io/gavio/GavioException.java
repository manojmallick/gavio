package io.gavio;

import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeSet;

/**
 * Base class for every error raised by Gavio. All Gavio errors derive from this
 * so callers can catch the whole family with one {@code catch}.
 */
public class GavioException extends RuntimeException {

    public GavioException(String message) {
        super(message);
    }

    public GavioException(String message, Throwable cause) {
        super(message, cause);
    }

    /** Raised when the gateway is misconfigured (e.g. no provider set). */
    public static class ConfigurationException extends GavioException {
        public ConfigurationException(String message) {
            super(message);
        }
    }

    /** Base class for provider-adapter failures. */
    public static class ProviderException extends GavioException {
        private final Integer statusCode;
        private final String providerRequestId;
        private final Long retryAfterMs;

        public ProviderException(String message) {
            this(message, (Throwable) null, null, null, null);
        }

        public ProviderException(String message, Throwable cause) {
            this(message, cause, null, null, null);
        }

        public ProviderException(String message, Integer statusCode, String providerRequestId) {
            this(message, null, statusCode, providerRequestId, null);
        }

        public ProviderException(
                String message, Throwable cause, Integer statusCode, String providerRequestId) {
            this(message, cause, statusCode, providerRequestId, null);
        }

        public ProviderException(
                String message, Throwable cause, Integer statusCode, String providerRequestId,
                Long retryAfterMs) {
            super(message, cause);
            this.statusCode = statusCode != null && statusCode >= 100 && statusCode <= 599 ? statusCode : null;
            this.providerRequestId = providerRequestId == null || providerRequestId.isBlank()
                    ? null
                    : providerRequestId.trim().substring(0, Math.min(512, providerRequestId.trim().length()));
            this.retryAfterMs = retryAfterMs != null && retryAfterMs >= 0 ? retryAfterMs : null;
        }

        public Integer statusCode() {
            return statusCode;
        }

        public String providerRequestId() {
            return providerRequestId;
        }

        /** Normalized provider retry/reset hint in milliseconds, when supplied. */
        public Long retryAfterMs() {
            return retryAfterMs;
        }
    }

    /** A provider request was cancelled before or after dispatch. */
    public static class ProviderCancelledException extends GavioException {
        private final boolean providerDispatched;
        private final Map<String, Object> costAssessment;

        public ProviderCancelledException(boolean providerDispatched) {
            super(providerDispatched
                    ? "provider request cancelled after dispatch; spend is unknown"
                    : "provider request cancelled before dispatch");
            this.providerDispatched = providerDispatched;
            Map<String, Object> assessment = new LinkedHashMap<>();
            assessment.put("status", providerDispatched ? "unknown" : "not-applicable");
            assessment.put("amount", null);
            assessment.put("amountUsd", null);
            assessment.put("reason", providerDispatched
                    ? "provider-acceptance-unknown"
                    : "cancelled-before-provider-dispatch");
            this.costAssessment = Collections.unmodifiableMap(assessment);
        }

        public boolean providerDispatched() {
            return providerDispatched;
        }

        public Map<String, Object> costAssessment() {
            return costAssessment;
        }
    }

    /** The provider could not be reached (network / health-check failure). */
    public static class ProviderUnavailableException extends ProviderException {
        public ProviderUnavailableException(String message) {
            super(message);
        }

        public ProviderUnavailableException(String message, Throwable cause) {
            super(message, cause);
        }

        public ProviderUnavailableException(String message, Integer statusCode, String providerRequestId) {
            super(message, statusCode, providerRequestId);
        }
    }

    /**
     * The provider returned a tool call whose arguments are not a JSON object, or one that lacks
     * a name or id (F-ADP-03). The message names the tool only — never the arguments, which may
     * hold PII.
     */
    public static class MalformedToolCallException extends ProviderException {
        public MalformedToolCallException(String message) {
            super(message);
        }
    }

    /** The provider returned a rate-limit (HTTP 429) signal. */
    public static class RateLimitException extends ProviderException {
        public RateLimitException(String message) {
            super(message);
        }

        public RateLimitException(String message, Integer statusCode, String providerRequestId) {
            super(message, statusCode, providerRequestId);
        }

        public RateLimitException(
                String message, Integer statusCode, String providerRequestId, Long retryAfterMs) {
            super(message, null, statusCode, providerRequestId, retryAfterMs);
        }
    }

    /** The provider returned a 5xx server error. */
    public static class ServerException extends ProviderException {
        public ServerException(String message) {
            super(message);
        }

        public ServerException(String message, Integer statusCode, String providerRequestId) {
            super(message, statusCode, providerRequestId);
        }
    }

    /** A request exceeded its configured timeout. */
    public static class TimeoutException extends ProviderException {
        public TimeoutException(String message) {
            super(message);
        }

        public TimeoutException(String message, Throwable cause) {
            super(message, cause);
        }
    }

    /** PiiGuard is in BLOCK mode and detected PII in the request. */
    public static class PiiBlockedException extends GavioException {
        private final List<String> entityTypes;

        public PiiBlockedException(List<String> entityTypes) {
            super("Request blocked: PII detected (" + String.join(", ", new TreeSet<>(entityTypes)) + ")");
            this.entityTypes = new ArrayList<>(entityTypes);
        }

        public List<String> entityTypes() {
            return List.copyOf(entityTypes);
        }
    }

    /** A request's residency selector does not match the provider endpoint. */
    public static class ResidencyPolicyBlockedException extends GavioException {
        private final Object requestedResidency;
        private final List<Map<String, String>> endpointRegions;
        private final String reason;

        public ResidencyPolicyBlockedException(
                Object requestedResidency, List<Map<String, String>> endpointRegions, String reason) {
            super("residency policy blocked provider call: " + reason);
            this.requestedResidency = requestedResidency;
            this.endpointRegions = List.copyOf(endpointRegions);
            this.reason = reason;
        }

        public Object requestedResidency() {
            return requestedResidency;
        }

        public List<Map<String, String>> endpointRegions() {
            return endpointRegions;
        }

        public String reason() {
            return reason;
        }
    }

    /** An MCP call was rejected by the configured server allow-list. */
    public static class McpGovernanceBlockedException extends GavioException {
        private final String server;
        private final String tool;
        private final String reason;

        public McpGovernanceBlockedException(String server, String tool, String reason) {
            super("MCP tool " + tool + " blocked by governance policy (" + reason + ")");
            this.server = server;
            this.tool = tool;
            this.reason = reason;
        }

        public String server() {
            return server;
        }

        public String tool() {
            return tool;
        }

        public String reason() {
            return reason;
        }
    }

    /** A hard budget cap was exceeded. Never swallow this — surface to user. */
    public static class BudgetExceededException extends GavioException {
        public BudgetExceededException(String message) {
            super(message);
        }
    }

    /**
     * A loop guard stopped a run that reached one of its limits (F-REL-09). The message names
     * the limit and the run's counts, never prompts or tool arguments. {@link #decision()} is the
     * verdict ({@code LoopGuardDecision.toMap()}), for callers that want to react.
     */
    public static class LoopGuardException extends GavioException {
        private final transient Map<String, Object> decision;

        public LoopGuardException(String message, Map<String, Object> decision) {
            super(message);
            // A verdict has legitimate nulls (e.g. repeatedToolCall), which Map.copyOf would reject.
            this.decision = decision == null
                    ? Map.of()
                    : Collections.unmodifiableMap(new LinkedHashMap<>(decision));
        }

        public Map<String, Object> decision() {
            return decision;
        }
    }

    /** The circuit breaker is open; the call was rejected without hitting the provider. */
    public static class CircuitOpenException extends ProviderUnavailableException {
        public CircuitOpenException(String message) {
            super(message);
        }
    }

    /** A local rate limit (requests/tokens per minute) was exceeded. */
    public static class RateLimitExceededException extends GavioException {
        public RateLimitExceededException(String message) {
            super(message);
        }
    }

    /** The caller's role is not permitted to use the requested model (RBAC). */
    public static class ModelNotAllowedException extends GavioException {
        public ModelNotAllowedException(String role, String model) {
            super("role '" + role + "' may not use model '" + model + "'");
        }
    }

    /** Output failed a guardrail validator with onFailure=ERROR. */
    public static class GuardrailViolationException extends GavioException {
        public GuardrailViolationException(String message) {
            super(message);
        }
    }

    /** Tool Runtime blocked invalid or stale tool context. */
    public static class ToolRuntimeException extends GavioException {
        public ToolRuntimeException(String message) {
            super(message);
        }
    }

    /** A prompt-injection attempt was detected and the guard is in block mode. */
    public static class PromptInjectionException extends GavioException {
        public PromptInjectionException(String message) {
            super(message);
        }
    }
}
