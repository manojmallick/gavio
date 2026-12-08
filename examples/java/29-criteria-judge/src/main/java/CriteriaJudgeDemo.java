import io.gavio.json.Json;
import io.gavio.prompts.CriteriaJudge;
import io.gavio.prompts.CriteriaJudgeAdapter;
import io.gavio.prompts.CriteriaJudgeConfig;
import io.gavio.prompts.CriteriaJudgeCriterion;
import io.gavio.prompts.CriteriaJudgeRequest;
import io.gavio.prompts.CriteriaJudgeResponse;
import io.gavio.prompts.CriteriaJudgeVerdict;
import io.gavio.prompts.EvalCase;
import io.gavio.prompts.EvalReport;
import io.gavio.prompts.EvalSuite;
import io.gavio.prompts.JudgeUnavailableException;
import io.gavio.prompts.PromptRegistry;
import io.gavio.prompts.PromptTemplate;
import io.gavio.types.Message;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;

/** Criteria judge with an unavailable primary and per-rubric results. */
public class CriteriaJudgeDemo {
    public static void main(String[] args) {
        PromptRegistry registry = new PromptRegistry();
        registry.register(new PromptTemplate(
                "support.reply",
                "1.0.0",
                List.of(
                        Message.of("system", "You are a concise support assistant."),
                        Message.of("user", "Explain the refund outcome for {{ customer }}.")),
                List.of("customer"),
                Map.of()));

        CriteriaJudgeConfig policy = new CriteriaJudgeConfig(List.of(
                new CriteriaJudgeCriterion("refund-policy", "Explain the refund policy."),
                new CriteriaJudgeCriterion("next-step", "Give a next step.")));
        EvalSuite suite = new EvalSuite("support-criteria", List.of(new EvalCase(
                "refund-explained",
                "support.reply",
                null,
                Map.of("customer", "Avery"),
                List.of(),
                Map.of(),
                null,
                null,
                policy)));

        CriteriaJudgeAdapter primary = new CriteriaJudgeAdapter() {
            @Override
            public String name() {
                return "primary";
            }

            @Override
            public CompletableFuture<CriteriaJudgeResponse> judge(CriteriaJudgeRequest request) {
                return CompletableFuture.failedFuture(new JudgeUnavailableException("primary judge is offline"));
            }
        };
        CriteriaJudgeAdapter fallback = new CriteriaJudgeAdapter() {
            @Override
            public String name() {
                return "local-fallback";
            }

            @Override
            public CompletableFuture<CriteriaJudgeResponse> judge(CriteriaJudgeRequest request) {
                return CompletableFuture.completedFuture(new CriteriaJudgeResponse(List.of(
                        new CriteriaJudgeVerdict("refund-policy", "pass", "Explains the outcome."),
                        new CriteriaJudgeVerdict("next-step", "fail", "No next step is offered."))));
            }
        };

        EvalReport report = suite.runAsync(
                registry,
                (_prompt, _case) -> "Your refund was approved.",
                null,
                new CriteriaJudge(primary, List.of(fallback))).join();
        String serialized = Json.write(report.toMap());
        System.out.println("passed=" + report.cases().get(0).passed());
        System.out.println("criteria=" + report.cases().get(0).criteriaJudge().toMap());
        System.out.println("raw_response_stored=" + serialized.contains("Your refund was approved."));
    }
}
