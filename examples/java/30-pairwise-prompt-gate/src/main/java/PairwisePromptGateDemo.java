import io.gavio.json.Json;
import io.gavio.prompts.EvalCase;
import io.gavio.prompts.EvalReport;
import io.gavio.prompts.EvalSuite;
import io.gavio.prompts.PairwiseJudge;
import io.gavio.prompts.PairwiseJudgeAdapter;
import io.gavio.prompts.PairwiseJudgeConfig;
import io.gavio.prompts.PairwiseJudgeRequest;
import io.gavio.prompts.PairwiseJudgeResponse;
import io.gavio.prompts.PromptEvalLink;
import io.gavio.prompts.PromptEvalWorkflow;
import io.gavio.prompts.PromptRegistry;
import io.gavio.prompts.PromptTemplate;
import io.gavio.prompts.PromptVersionGate;
import io.gavio.types.Message;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;

/** Pairwise prompt comparison that contributes to an existing version gate. */
public class PairwisePromptGateDemo {
    public static void main(String[] args) {
        PromptRegistry registry = new PromptRegistry(List.of(
                template("1.0.0"),
                template("2.0.0")));
        PairwiseJudgeConfig policy = new PairwiseJudgeConfig("Prefer the more correct and helpful answer.");
        EvalSuite suite = new EvalSuite("support-pairwise", List.of(new EvalCase(
                "password-reset",
                "support.reply",
                "2.0.0",
                Map.of("customer", "Avery"),
                List.of(),
                Map.of(),
                null,
                null,
                null,
                policy)));

        PairwiseJudgeAdapter localJudge = new PairwiseJudgeAdapter() {
            @Override
            public String name() {
                return "local-pairwise";
            }

            @Override
            public CompletableFuture<PairwiseJudgeResponse> judge(PairwiseJudgeRequest request) {
                String preference = request.firstResponse().length() > request.secondResponse().length()
                        ? "first"
                        : "second";
                return CompletableFuture.completedFuture(new PairwiseJudgeResponse(preference));
            }
        };
        EvalReport report = suite.runAsync(
                        registry,
                        (prompt, testCase) -> "2.0.0".equals(prompt.lineage().templateVersion())
                                ? "Open account settings, choose Security, and select Reset password. Follow the link sent to your email."
                                : "Use the reset link.",
                        null,
                        null,
                        new PairwiseJudge(List.of(localJudge)))
                .join();
        PromptVersionGate gate = PromptEvalWorkflow.evaluate(
                report,
                new PromptEvalLink("support.reply", "2.0.0", "support-pairwise", null, null, 0.0, Map.of()));
        String serialized = Json.write(report.toMap());
        System.out.println("gate_passed=" + gate.passed());
        System.out.println("pairwise=" + report.cases().get(0).pairwiseJudge().toMap());
        System.out.println("raw_responses_stored=" + serialized.contains("Use the reset link."));
    }

    private static PromptTemplate template(String version) {
        return new PromptTemplate(
                "support.reply",
                version,
                List.of(Message.of("user", "Reset password for {{ customer }}.")),
                List.of("customer"),
                Map.of());
    }
}
