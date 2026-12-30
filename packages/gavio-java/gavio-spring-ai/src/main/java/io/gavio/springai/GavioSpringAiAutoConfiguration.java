package io.gavio.springai;

import io.gavio.Gateway;
import io.gavio.GavioBuilder;
import io.gavio.interceptors.Interceptor;
import io.gavio.interceptors.audit.AuditInterceptor;
import io.gavio.interceptors.audit.AuditSink;
import io.gavio.interceptors.audit.sinks.StdoutSink;
import io.gavio.interceptors.pii.PiiGuard;
import org.springframework.ai.chat.model.ChatModel;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.beans.factory.config.ConfigurableListableBeanFactory;
import org.springframework.boot.autoconfigure.AutoConfiguration;
import org.springframework.boot.autoconfigure.condition.ConditionalOnClass;
import org.springframework.boot.autoconfigure.condition.ConditionalOnMissingBean;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.context.annotation.Bean;
import org.springframework.core.Ordered;
import org.springframework.core.annotation.Order;

/** Conditional Spring Boot setup for the Gavio Spring AI model bridge. */
@AutoConfiguration
@ConditionalOnClass(ChatModel.class)
@ConditionalOnProperty(prefix = "gavio.spring-ai", name = "delegate-bean-name")
@EnableConfigurationProperties(GavioSpringAiProperties.class)
public class GavioSpringAiAutoConfiguration {

    @Bean(name = "gavioSpringAiProviderAdapter")
    @ConditionalOnMissingBean(SpringAiProviderAdapter.class)
    SpringAiProviderAdapter gavioSpringAiProviderAdapter(
            ConfigurableListableBeanFactory beanFactory, GavioSpringAiProperties properties) {
        ChatModel delegate = resolveDelegate(beanFactory, properties.getDelegateBeanName());
        return new SpringAiProviderAdapter(
                delegate, properties.getProviderName(), properties.configuredEndpointRegions());
    }

    @Bean
    @Order(Ordered.HIGHEST_PRECEDENCE)
    @ConditionalOnMissingBean(AuditInterceptor.class)
    @ConditionalOnProperty(
            prefix = "gavio.spring-ai.governance", name = "audit-enabled", havingValue = "true")
    AuditInterceptor gavioSpringAiAuditInterceptor(ObjectProvider<AuditSink> sinks) {
        return AuditInterceptor.builder().sink(sinks.getIfAvailable(StdoutSink::new)).build();
    }

    @Bean
    @Order(Ordered.HIGHEST_PRECEDENCE + 1)
    @ConditionalOnMissingBean(PiiGuard.class)
    @ConditionalOnProperty(
            prefix = "gavio.spring-ai.governance", name = "pii-enabled", havingValue = "true")
    PiiGuard gavioSpringAiPiiGuard() {
        return new PiiGuard();
    }

    @Bean(name = "gavioSpringAiGateway")
    @ConditionalOnMissingBean(name = "gavioSpringAiGateway")
    Gateway gavioSpringAiGateway(
            SpringAiProviderAdapter adapter,
            ObjectProvider<Interceptor> interceptors,
            GavioSpringAiProperties properties) {
        GavioBuilder builder = Gateway.builder()
                .model(properties.getModel())
                .adapter(adapter);
        interceptors.orderedStream().forEach(builder::use);
        return builder.build();
    }

    @Bean(name = "gavioSpringAiChatModel")
    @ConditionalOnMissingBean(GavioChatModel.class)
    GavioChatModel gavioSpringAiChatModel(
            @Qualifier("gavioSpringAiGateway")
            Gateway gateway,
            SpringAiProviderAdapter adapter,
            GavioSpringAiProperties properties) {
        return new GavioChatModel(
                gateway,
                adapter,
                adapter.defaultOptions(),
                properties.getModel(),
                properties.residencyRequirement());
    }

    private static ChatModel resolveDelegate(ConfigurableListableBeanFactory beanFactory, String beanName) {
        if (beanName == null || beanName.isBlank()) {
            throw new IllegalStateException("gavio.spring-ai.delegate-bean-name must name a Spring AI ChatModel bean");
        }
        Class<?> beanType = beanFactory.getType(beanName);
        if (beanType != null && GavioChatModel.class.isAssignableFrom(beanType)) {
            throw new IllegalStateException(
                    "gavio.spring-ai.delegate-bean-name must point to the underlying Spring AI provider model, "
                            + "not the Gavio wrapper");
        }
        try {
            return beanFactory.getBean(beanName, ChatModel.class);
        } catch (RuntimeException failure) {
            throw new IllegalStateException(
                    "Cannot resolve Spring AI ChatModel bean '" + beanName
                            + "' configured by gavio.spring-ai.delegate-bean-name",
                    failure);
        }
    }
}
