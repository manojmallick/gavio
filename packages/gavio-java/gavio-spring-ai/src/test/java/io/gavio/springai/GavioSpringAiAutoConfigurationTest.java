package io.gavio.springai;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

import io.gavio.Gateway;
import io.gavio.interceptors.audit.AuditInterceptor;
import io.gavio.interceptors.pii.PiiGuard;
import org.junit.jupiter.api.Test;
import org.springframework.ai.chat.messages.UserMessage;
import org.springframework.ai.chat.model.ChatModel;
import org.springframework.ai.chat.model.ChatResponse;
import org.springframework.ai.chat.prompt.ChatOptions;
import org.springframework.ai.chat.prompt.Prompt;
import org.springframework.boot.autoconfigure.AutoConfigurations;
import org.springframework.boot.test.context.runner.ApplicationContextRunner;
import reactor.core.publisher.Flux;

class GavioSpringAiAutoConfigurationTest {

    private final ApplicationContextRunner runner = new ApplicationContextRunner()
            .withConfiguration(AutoConfigurations.of(GavioSpringAiAutoConfiguration.class));

    @Test
    void remainsInactiveUntilAnUnderlyingModelIsSelected() {
        runner.run(context -> {
            assertTrue(!context.containsBean("gavioSpringAiChatModel"));
            assertTrue(!context.containsBean("gavioSpringAiGateway"));
        });
    }

    @Test
    void wrapsTheExplicitDelegateAndEnablesConfiguredGovernance() {
        RecordingChatModel chosen = new RecordingChatModel();
        RecordingChatModel other = new RecordingChatModel();

        runner.withBean("chosenProvider", ChatModel.class, () -> chosen)
                .withBean("otherProvider", ChatModel.class, () -> other)
                .withPropertyValues(
                        "gavio.spring-ai.delegate-bean-name=chosenProvider",
                        "gavio.spring-ai.model=spring-ai-test",
                        "gavio.spring-ai.provider-name=mock",
                        "gavio.spring-ai.residency-jurisdiction=eu",
                        "gavio.spring-ai.endpoint-regions[0].id=eu-west-1",
                        "gavio.spring-ai.endpoint-regions[0].jurisdiction=eu",
                        "gavio.spring-ai.governance.pii-enabled=true",
                        "gavio.spring-ai.governance.audit-enabled=true")
                .run(context -> {
                    assertNull(context.getStartupFailure());
                    assertNotNull(context.getBean("gavioSpringAiGateway", Gateway.class));
                    assertTrue(context.getBean("gavioSpringAiChatModel") instanceof GavioChatModel);
                    assertNotNull(context.getBean(PiiGuard.class));
                    assertNotNull(context.getBean(AuditInterceptor.class));

                    context.getBean(GavioChatModel.class).call(new Prompt(new UserMessage("hello")));

                    assertEquals(1, chosen.prompts);
                    assertEquals(0, other.prompts);
                });
    }

    @Test
    void rejectsUsingTheGavioWrapperAsItsOwnDelegate() {
        runner.withPropertyValues("gavio.spring-ai.delegate-bean-name=gavioSpringAiChatModel")
                .run(context -> {
                    assertNotNull(context.getStartupFailure());
                    assertTrue(context.getStartupFailure().getMessage().contains("underlying Spring AI provider"));
                });
    }

    private static final class RecordingChatModel implements ChatModel {
        private int prompts;

        @Override
        public ChatResponse call(Prompt prompt) {
            prompts++;
            return GavioChatModelTest.response("answer", java.util.List.of());
        }

        @Override
        public Flux<ChatResponse> stream(Prompt prompt) {
            return Flux.defer(() -> Flux.just(call(prompt)));
        }

        @Override
        public ChatOptions getOptions() {
            return ChatOptions.builder().model("chosen-model").build();
        }
    }
}
