package io.gavio.example.springai;

import io.gavio.interceptors.audit.AuditRecord;
import io.gavio.interceptors.audit.AuditSink;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CopyOnWriteArrayList;
import org.springframework.ai.chat.messages.AssistantMessage;
import org.springframework.ai.chat.messages.UserMessage;
import org.springframework.ai.chat.metadata.ChatGenerationMetadata;
import org.springframework.ai.chat.metadata.ChatResponseMetadata;
import org.springframework.ai.chat.metadata.DefaultUsage;
import org.springframework.ai.chat.model.ChatModel;
import org.springframework.ai.chat.model.ChatResponse;
import org.springframework.ai.chat.model.Generation;
import org.springframework.ai.chat.prompt.ChatOptions;
import org.springframework.ai.chat.prompt.Prompt;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.context.ConfigurableApplicationContext;
import reactor.core.publisher.Flux;

/** Small Spring AI application that demonstrates Gavio governance with a local mock model. */
@SpringBootApplication
public class SpringAiDemoApplication {

    private static final String EMAIL = "ivy@example.com";

    public static void main(String[] args) {
        try (ConfigurableApplicationContext context = SpringApplication.run(SpringAiDemoApplication.class, args)) {
            ChatModel model = context.getBean("gavioSpringAiChatModel", ChatModel.class);
            ChatResponse response = model.call(new Prompt(new UserMessage(
                    "Please help me draft a reply. Contact " + EMAIL + " if you need more information.")));

            @SuppressWarnings("unchecked")
            Map<String, Object> gavio = (Map<String, Object>) response.getMetadata().get("gavio");
            var usage = response.getMetadata().getUsage();
            AuditRecord audit = context.getBean(SampleAuditSink.class).lastRecord();
            if (!audit.piiEntityTypes().contains("EMAIL")) {
                throw new IllegalStateException("PII detection was not recorded in the audit evidence");
            }
            if (audit.dataResidency().isEmpty()
                    || !"allow".equals(audit.dataResidency().get(0).get("outcome"))) {
                throw new IllegalStateException("EU residency was not allowed and recorded");
            }

            System.out.println("response=" + response.getResult().getOutput().getText());
            System.out.println("traceId=" + gavio.get("traceId"));
            System.out.println("provider=" + gavio.get("provider") + " model=" + gavio.get("model"));
            System.out.println("promptTokens=" + usage.getPromptTokens()
                    + " completionTokens=" + usage.getCompletionTokens());
            System.out.println("interceptors=" + gavio.get("interceptorsFired"));
            System.out.println("auditPiiTypes=" + audit.piiEntityTypes());
            System.out.println("auditResidency=" + audit.dataResidency());
        }
    }

    @org.springframework.context.annotation.Bean(name = "localProviderChatModel")
    ChatModel localProviderChatModel() {
        return new LocalProviderChatModel();
    }

    @org.springframework.context.annotation.Bean
    SampleAuditSink sampleAuditSink() {
        return new SampleAuditSink();
    }

    private static final class LocalProviderChatModel implements ChatModel {
        @Override
        public ChatResponse call(Prompt prompt) {
            boolean emailForwarded = prompt.getContents().contains(EMAIL);
            System.out.println("mockDelegate.emailForwarded=" + emailForwarded);
            if (emailForwarded) {
                throw new IllegalStateException("PII reached the Spring AI provider delegate");
            }

            AssistantMessage answer = AssistantMessage.builder()
                    .content("I can help draft that reply. The contact detail stays protected by the runtime.")
                    .build();
            Generation generation = new Generation(
                    answer, ChatGenerationMetadata.builder().finishReason("stop").build());
            return new ChatResponse(
                    List.of(generation),
                    ChatResponseMetadata.builder()
                            .model("local-mock-model")
                            .usage(new DefaultUsage(14, 12))
                            .build());
        }

        @Override
        public Flux<ChatResponse> stream(Prompt prompt) {
            return Flux.defer(() -> Flux.just(call(prompt)));
        }

        @Override
        public ChatOptions getOptions() {
            return ChatOptions.builder().model("local-mock-model").build();
        }
    }

    static final class SampleAuditSink implements AuditSink {
        private final List<AuditRecord> records = new CopyOnWriteArrayList<>();

        @Override
        public CompletableFuture<Void> write(AuditRecord record) {
            records.add(record);
            return CompletableFuture.completedFuture(null);
        }

        AuditRecord lastRecord() {
            if (records.isEmpty()) {
                throw new IllegalStateException("Gavio did not write an audit record");
            }
            return records.get(records.size() - 1);
        }
    }
}
