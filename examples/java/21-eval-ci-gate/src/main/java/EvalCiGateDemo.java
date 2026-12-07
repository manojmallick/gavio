import io.gavio.json.Json;
import io.gavio.prompts.EvalRunResult;
import io.gavio.prompts.EvalRunner;
import java.nio.file.Path;
import java.util.List;

/** Deterministic eval runner example with a baseline and prompt gate. */
public final class EvalCiGateDemo {
    public static void main(String[] args) {
        EvalRunner.Options options = new EvalRunner.Options(
                List.of(), 0.9, Path.of("baseline-report.json"), 0.0);
        EvalRunResult result = EvalRunner.run(Path.of("suite.json"), options);
        String report = Json.write(result.toMap());
        if (report.contains("No payment details are needed")
                || report.contains("security queue for account recovery")) {
            throw new IllegalStateException("raw candidate output was included in the eval report");
        }
        if (!result.passed()) {
            throw new IllegalStateException("release gate failed: " + result.gate().reasons());
        }
        System.out.printf("score=%s baseline=%s delta=%s%n",
                result.report().score(), result.gate().baselineScore(), result.gate().scoreDelta());
        System.out.printf("passed=%s workflow=%s raw_output_stored=false%n",
                result.passed(), result.workflow() == null ? "not linked" : result.workflow().passed());
    }
}
