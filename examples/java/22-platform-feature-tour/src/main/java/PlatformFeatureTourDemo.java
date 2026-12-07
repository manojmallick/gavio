import io.gavio.Gateway;
import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.exporters.JsonlRuntimeExporter;
import io.gavio.exporters.OtelSpanExporter;
import io.gavio.integrations.IntegrationAdapters;
import io.gavio.interceptors.audit.AuditChain;
import io.gavio.interceptors.audit.AuditInterceptor;
import io.gavio.interceptors.audit.AuditRecord;
import io.gavio.interceptors.audit.AuditSink;
import io.gavio.interceptors.cache.HashingEmbedder;
import io.gavio.interceptors.cache.SemanticCache;
import io.gavio.interceptors.governance.BudgetPolicyV2;
import io.gavio.interceptors.governance.CostGovernanceReport;
import io.gavio.interceptors.metrics.MetricsInterceptor;
import io.gavio.interceptors.pii.PiiGuard;
import io.gavio.interceptors.pii.policy.PolicyPacks;
import io.gavio.interceptors.toolruntime.ToolRuntimeInterceptor;
import io.gavio.json.Json;
import io.gavio.platform.PlatformRuntime;
import io.gavio.platform.PlatformRuntimeVerification;
import io.gavio.prompts.EvalAssertion;
import io.gavio.prompts.EvalCase;
import io.gavio.prompts.EvalReport;
import io.gavio.prompts.EvalSuite;
import io.gavio.prompts.PromptRegistry;
import io.gavio.prompts.PromptTemplate;
import io.gavio.trust.ProductionTrust;
import io.gavio.trust.ProductionTrustVerification;
import io.gavio.types.Message;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;

/** Offline tour across Gavio's core platform surfaces. */
public final class PlatformFeatureTourDemo {
    public static void main(String[] args) {
        List<AuditRecord> auditRecords = new ArrayList<>();
        List<String> eventLines = new ArrayList<>();
        List<String> spanLines = new ArrayList<>();
        MetricsInterceptor metrics = new MetricsInterceptor();
        AuditSink sink = record -> {
            auditRecords.add(record);
            return CompletableFuture.completedFuture(null);
        };
        Gateway gateway = Gateway.builder()
                .devMode(true)
                .use(AuditInterceptor.builder().sink(sink).hashChain(true).build())
                .use(PiiGuard.builder().scanners(PolicyPacks.scanners(PolicyPacks.core(), PolicyPacks.fintech())).build())
                .use(SemanticCache.builder().embedder(new HashingEmbedder()).build())
                .use(metrics)
                .exporter(new JsonlRuntimeExporter(eventLines::add))
                .exporter(new OtelSpanExporter(spanLines::add, "gavio-platform-feature-tour"))
                .build();

        GavioRequest request = GavioRequest.builder()
                .message("user", "Summarise the support account for jan@example.com and IBAN NL91 ABNA 0417 1643 00.")
                .metadata("tenant", "acme")
                .metadata("feature", "support-chat")
                .agentId("support-agent")
                .build();
        GavioResponse first = gateway.complete(request).join();
        GavioResponse second = gateway.complete(request).join();
        boolean chainValid = AuditChain.verifyChain(auditRecords);
        if (!second.cacheHit() || !chainValid) {
            throw new IllegalStateException("cache or audit-chain verification failed");
        }

        List<Map<String, Object>> costSummaries = auditRecords.stream().map(record -> Map.<String, Object>of(
                "traceId", record.traceId(), "provider", record.provider(), "model", record.model(),
                "status", "ok", "latencyMs", record.latencyMs(), "costUsd", record.costUsd(),
                "cacheHit", record.cacheHit(), "tenant", "acme", "feature", "support-chat")).toList();
        BudgetPolicyV2 budget = new BudgetPolicyV2(
                "tenant-acme-daily", "tenant", "acme", "daily", 0.01, 0.8,
                "block", List.of(0.5, 0.8), null, Map.of());
        Map<String, Object> costReport = CostGovernanceReport.build(
                costSummaries, List.of(budget), "tenant", null, 0.5);
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> budgetRollups = (List<Map<String, Object>>) costReport.get("budgets");
        if (budgetRollups == null || budgetRollups.isEmpty()) throw new IllegalStateException("cost budget rollup missing");

        List<Map<String, Object>> events = eventLines.stream().map(Json::parseObject).toList();
        String eventData = Json.write(events.stream().map(event -> event.get("data")).toList());
        boolean contentFree = !eventData.contains("\"messages\"")
                && !eventData.contains("\"content\"")
                && !eventData.contains("\"diff\"");
        if (!contentFree) throw new IllegalStateException("runtime events unexpectedly contain request content");
        long metricsLineCount = metrics.metrics().render().lines().count();
        if (spanLines.isEmpty() || metricsLineCount == 0) {
            throw new IllegalStateException("OTel spans or Prometheus metrics were not emitted");
        }

        PromptRegistry registry = new PromptRegistry();
        registry.register(new PromptTemplate(
                "support.reply", "1.0.0",
                List.of(Message.of("system", "Reply briefly and safely."),
                        Message.of("user", "Help {{ customer }} with {{ topic }}.")),
                List.of("customer", "topic"), Map.of()));
        EvalSuite suite = new EvalSuite("platform-tour-smoke", List.of(new EvalCase(
                "reply-has-topic", "support.reply", null,
                Map.of("customer", "Avery", "topic", "refund"),
                List.of(new EvalAssertion("contains", "refund", false)), Map.of())));
        EvalReport evalReport = suite.run(registry, (prompt, testCase) -> "Avery, your refund request is being reviewed.");
        if (evalReport.score() != 1.0) throw new IllegalStateException("deterministic prompt eval failed");

        Map<String, Object> toolContext = Map.of(
                "now", "2026-12-07T12:00:30Z",
                "permissions", List.of("crm.read"),
                "approvals", List.of(Map.of(
                        "toolId", "customer-lookup", "approved", true,
                        "approvedBy", "support-lead", "expiresAt", "2026-12-07T12:10:00Z")),
                "calls", List.of(Map.of(
                        "id", "customer-lookup",
                        "name", "crm.lookup",
                        "source", "crm",
                        "created_at", "2026-12-07T12:00:20Z",
                        "confidence", 0.98,
                        "risk", "high",
                        "permissions", List.of("crm.read"),
                        "requires_approval", true,
                        "result", Map.of("customer_tier", "gold"),
                        "output_schema", Map.of("required", List.of("customer_tier"),
                                "properties", Map.of("customer_tier", "string")))));
        Map<String, Object> toolDecision = ToolRuntimeInterceptor.analyze(toolContext);
        List<?> violations = (List<?>) toolDecision.get("violations");
        if (violations != null && !violations.isEmpty()) throw new IllegalStateException("approved tool call was rejected");

        Map<String, Object> integration = IntegrationAdapters.payload(
                "promptfoo",
                Map.of("traceId", first.traceId(), "type", "trace.end",
                        "data", Map.of("status", "ok", "provider", "mock", "model", first.model(),
                                "content", "private response text")),
                Map.of("tenant", "acme", "feature", "support-chat", "prompt", "private prompt text"),
                "support.release");
        if (Json.write(integration).contains("private response text")) {
            throw new IllegalStateException("integration payload exposed response content");
        }

        List<String> eventTypes = events.stream().map(event -> String.valueOf(event.get("type"))).toList();
        Map<String, Object> trust = ProductionTrust.builder("trust-platform-tour-2026-12-07")
                .generatedAt("2026-12-07T12:00:00Z")
                .release("3.2.2", "v3.2.2", "local-example")
                .runtime("dev", "example", false, "metadata_only")
                .auditChain(auditRecords.size(), chainValid,
                        auditRecords.get(0).contentHash(), auditRecords.get(auditRecords.size() - 1).contentHash())
                .runtimeEvents(events.size(), contentFree, eventTypes)
                .addControl("eval_suite", "platform-tour-smoke", "pass", "PlatformFeatureTourDemo.java")
                .addControl("tool_runtime", "customer-lookup", "pass", "PlatformFeatureTourDemo.java")
                .addDocument("Platform Feature Tour", "README.md", "")
                .build();
        ProductionTrustVerification trustVerification = ProductionTrust.verify(trust);
        if (!trustVerification.valid()) throw new IllegalStateException("production trust bundle did not verify");

        Map<String, Object> profile = PlatformRuntime.builder("platform-feature-tour")
                .generatedAt("2026-12-07T12:00:00Z")
                .sdk("gavio", "3.2.2")
                .runtime(Map.of("environment", "dev", "provider", "mock", "model", first.model(),
                        "eventExportMode", "metadata_only", "controlPlaneEnabled", false, "policySource", "example"))
                .surfaces(List.of("runtime_events", "audit_hashes", "policy_packs", "cost_governance", "tool_runtime", "trust_evidence",
                        "prompt_evals", "integration_catalog"))
                .exporters(List.of("jsonl"))
                .integrations(List.of("promptfoo"))
                .controls(List.of(
                        Map.of("id", "gavio.core-pii", "type", "policy_pack", "status", "pass"),
                        Map.of("id", "tenant-acme-daily", "type", "budget_policy", "status", "pass"),
                        Map.of("id", "platform-tour-smoke", "type", "eval_suite", "status", "pass"),
                        Map.of("id", "customer-lookup", "type", "tool_runtime", "status", "pass")))
                .evidence(Map.of(
                        "auditChain", Map.of("recordCount", auditRecords.size(), "verified", chainValid),
                        "runtimeEvents", Map.of("eventCount", events.size(), "contentFree", contentFree),
                        "trustBundle", Map.of("present", true, "verified", trustVerification.valid())))
                .build();
        PlatformRuntimeVerification profileVerification = PlatformRuntime.verify(profile);
        @SuppressWarnings("unchecked")
        Map<String, Object> readiness = (Map<String, Object>) profile.get("readiness");
        if (!profileVerification.valid()) throw new IllegalStateException("runtime profile did not verify");

        System.out.printf("features=audit_privacy_policy_packs_cache,cost_governance,runtime_export_otel_metrics,prompt_evals,tool_runtime,integrations,trust,platform_profile%n");
        System.out.printf("requests first_model=%s second_cache_hit=%s audit_chain_valid=%s%n",
                first.model(), second.cacheHit(), chainValid);
        System.out.printf("runtime event_count=%d content_free=%s otel_spans=%d metrics_lines=%d integration=%s%n",
                events.size(), contentFree, spanLines.size(), metricsLineCount, integration.get("kind"));
        System.out.printf("governance budget_status=%s tenant_requests=%s%n",
                budgetRollups.get(0).get("status"), ((Map<?, ?>) costReport.get("groups")).get("acme"));
        System.out.printf("eval suite=%s score=%.1f%n", "platform-tour-smoke", evalReport.score());
        System.out.printf("trust_valid=%s profile_valid=%s platform_ready=%s readiness_gaps=%s%n",
                trustVerification.valid(), profileVerification.valid(), readiness.get("ready"), readiness.get("gaps"));
    }
}
