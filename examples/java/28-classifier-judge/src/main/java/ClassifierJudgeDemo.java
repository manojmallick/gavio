import io.gavio.prompts.ClassifierJudge;
import io.gavio.prompts.ClassifierJudgeConfig;
import io.gavio.prompts.ClassifierJudgeResponse;
import io.gavio.prompts.EvalCase;
import io.gavio.prompts.EvalReport;
import io.gavio.prompts.EvalSuite;
import io.gavio.prompts.JudgeAdapter;
import io.gavio.prompts.JudgeRequest;
import io.gavio.prompts.JudgeUnavailableException;
import io.gavio.prompts.PromptRegistry;
import io.gavio.prompts.PromptTemplate;
import io.gavio.types.Message;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;

/** Classifier judge with an unavailable primary and local fallback. */
public class ClassifierJudgeDemo {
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

        ClassifierJudgeConfig policy = new ClassifierJudgeConfig(
                "The answer accurately explains whether the refund was approved.",
                0.8,
                "escalate",
                "pass_with_flag",
                "fail");
        EvalSuite suite = new EvalSuite("support-semantic", List.of(new EvalCase(
                "refund-explained",
                "support.reply",
                null,
                Map.of("customer", "Avery"),
                List.of(),
                Map.of(),
                null,
                policy)));

        JudgeAdapter primary = new JudgeAdapter() {
            @Override
            public String name() {
                return "primary";
            }

            @Override
            public CompletableFuture<ClassifierJudgeResponse> judge(JudgeRequest request) {
                return CompletableFuture.failedFuture(new JudgeUnavailableException("primary judge is offline"));
            }
        };
        JudgeAdapter fallback = new JudgeAdapter() {
            @Override
            public String name() {
                return "local-fallback";
            }

            @Override
            public CompletableFuture<ClassifierJudgeResponse> judge(JudgeRequest request) {
                return CompletableFuture.completedFuture(new ClassifierJudgeResponse("pass", 0.93));
            }
        };

        EvalReport report = suite.runAsync(
                registry,
                (_prompt, _case) -> "Your refund was approved.",
                new ClassifierJudge(primary, List.of(fallback))).join();
        String serialized = io.gavio.json.Json.write(report.toMap());
        System.out.println("passed=" + report.cases().get(0).passed());
        System.out.println("judge=" + report.cases().get(0).judge().toMap());
        System.out.println("raw_response_stored=" + serialized.contains("Your refund was approved."));
    }
}
