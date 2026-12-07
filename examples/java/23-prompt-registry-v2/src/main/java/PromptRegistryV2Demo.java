import io.gavio.prompts.PromptDiff;
import io.gavio.prompts.PromptRegistry;
import io.gavio.prompts.PromptTemplate;
import io.gavio.prompts.RenderedPrompt;
import java.nio.file.Path;
import java.util.Map;

/** Verifies, renders, and compares a signed file-backed prompt manifest. */
public final class PromptRegistryV2Demo {
    public static void main(String[] args) throws Exception {
        PromptRegistry registry = PromptRegistry.fromFile(Path.of("prompts.json"), "registry-v2-test-secret");
        PromptTemplate selected = registry.get("support.reply", "^1.0.0");
        RenderedPrompt rendered = registry.render("support.reply", Map.of(
                "customerName", "Avery", "topic", "refund status", "orderId", "A-100"), "^1.0.0");
        PromptDiff diff = registry.diff("support.reply", "1.0.0", "1.1.0");

        String approval = selected.approval() == null ? "unreviewed" : "present";
        System.out.printf("selected=%s@%s approval=%s%n", selected.id(), selected.version(), approval);
        System.out.println(rendered.messages().get(rendered.messages().size() - 1).content());
        System.out.println("metadata_safe_changes=" + diff.changes().size());
    }
}
