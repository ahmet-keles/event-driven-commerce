package com.ahmetkeles.inventoryservice.config;

import org.junit.jupiter.api.Test;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.boot.context.properties.bind.validation.BindValidationException;
import org.springframework.boot.test.context.runner.ApplicationContextRunner;
import org.springframework.context.annotation.Configuration;

import java.time.Duration;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * Proves that dangerous Kafka retry configuration refuses to start the
 * application instead of running with it. Zero attempts contradicts the
 * field's own contract — "total delivery attempts, including the first" —
 * so the config cannot mean what it says, a non-positive interval removes
 * the backoff entirely, and a multiplier below 1 shrinks the delay after
 * every failure instead of growing it, turning the retry policy into a
 * hammer on a broken dependency — so these values must die at binding, not
 * in production.
 */
class KafkaRetryPropertiesValidationTest {

    private final ApplicationContextRunner contextRunner =
            new ApplicationContextRunner()
                    .withUserConfiguration(KafkaRetryConfig.class);

    @Configuration
    @EnableConfigurationProperties(KafkaRetryProperties.class)
    static class KafkaRetryConfig {
    }

    @Test
    void defaultsAreValidAndBind() {
        contextRunner.run(context -> {
            assertNull(context.getStartupFailure());

            KafkaRetryProperties properties =
                    context.getBean(KafkaRetryProperties.class);
            assertEquals(4, properties.getAttempts());
            assertEquals(Duration.ofMillis(500),
                    properties.getInitialInterval());
            assertEquals(2.0, properties.getMultiplier());
            assertEquals(Duration.ofSeconds(5), properties.getMaxInterval());
        });
    }

    @Test
    void singleAttemptIsValidAndBinds() {
        contextRunner
                .withPropertyValues("app.kafka.retry.attempts=1")
                .run(context -> {
                    assertNull(context.getStartupFailure());

                    KafkaRetryProperties properties =
                            context.getBean(KafkaRetryProperties.class);
                    assertEquals(1, properties.getAttempts());
                });
    }

    @Test
    void multiplierOfExactlyOneIsValidAndBinds() {
        contextRunner
                .withPropertyValues("app.kafka.retry.multiplier=1.0")
                .run(context -> {
                    assertNull(context.getStartupFailure());

                    KafkaRetryProperties properties =
                            context.getBean(KafkaRetryProperties.class);
                    assertEquals(1.0, properties.getMultiplier());
                });
    }

    @Test
    void nonPositiveAttemptsFailsStartup() {
        assertRejected("app.kafka.retry.attempts=0");
        assertRejected("app.kafka.retry.attempts=-1");
    }

    @Test
    void zeroInitialIntervalFailsStartup() {
        assertRejected("app.kafka.retry.initial-interval=0s");
    }

    @Test
    void negativeInitialIntervalFailsStartup() {
        assertRejected("app.kafka.retry.initial-interval=-500ms");
    }

    @Test
    void multiplierBelowOneFailsStartup() {
        assertRejected("app.kafka.retry.multiplier=0.99");
        assertRejected("app.kafka.retry.multiplier=0");
        assertRejected("app.kafka.retry.multiplier=-2.0");
    }

    @Test
    void zeroMaxIntervalFailsStartup() {
        assertRejected("app.kafka.retry.max-interval=0s");
    }

    @Test
    void negativeMaxIntervalFailsStartup() {
        assertRejected("app.kafka.retry.max-interval=-5s");
    }

    private void assertRejected(String property) {
        contextRunner
                .withPropertyValues(property)
                .run(context -> {
                    Throwable failure = context.getStartupFailure();

                    assertNotNull(failure,
                            "startup must fail for " + property);
                    assertTrue(hasCause(failure, BindValidationException.class),
                            property + " must fail property validation, "
                                    + "but failed with: " + failure);
                });
    }

    private static boolean hasCause(
            Throwable throwable, Class<? extends Throwable> type) {
        for (Throwable cause = throwable; cause != null;
                cause = cause.getCause()) {
            if (type.isInstance(cause)) {
                return true;
            }
        }
        return false;
    }
}
