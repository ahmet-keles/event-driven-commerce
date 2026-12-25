package com.ahmetkeles.orderservice.config;

import jakarta.validation.constraints.DecimalMin;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Positive;
import org.hibernate.validator.constraints.time.DurationMin;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.validation.annotation.Validated;

import java.time.Duration;

/**
 * Consumer failure policy for {@code @KafkaListener} methods.
 *
 * <p>Spring Kafka's out-of-the-box policy is 10 delivery attempts with no delay,
 * after which the record is logged and dropped. These properties replace that
 * with a bounded, backed-off policy whose exhausted records are published to a
 * dead-letter topic.
 *
 * <p>All bounds are validated at startup and the application refuses to boot
 * on a value that contradicts the policy: zero attempts cannot mean what it
 * says (the first delivery still happens), a non-positive interval removes
 * the backoff, and a multiplier below 1 shrinks the delay on every retry
 * instead of growing it.
 */
@Validated
@ConfigurationProperties(prefix = "app.kafka.retry")
public class KafkaRetryProperties {

    /**
     * Total number of delivery attempts, including the first one.
     * A value of 1 disables retries and sends the first failure straight to the
     * dead-letter topic.
     */
    @Positive
    private int attempts = 4;

    /** Delay before the second delivery attempt. */
    @NotNull
    @DurationMin(millis = 1)
    private Duration initialInterval = Duration.ofMillis(500);

    /**
     * Factor applied to the delay after each failed attempt. A value of 1
     * keeps the delay fixed at {@code initialInterval}.
     */
    @DecimalMin("1.0")
    private double multiplier = 2.0;

    /** Upper bound for the delay between attempts. */
    @NotNull
    @DurationMin(millis = 1)
    private Duration maxInterval = Duration.ofSeconds(5);

    public int getAttempts() {
        return attempts;
    }

    public void setAttempts(int attempts) {
        this.attempts = attempts;
    }

    public Duration getInitialInterval() {
        return initialInterval;
    }

    public void setInitialInterval(Duration initialInterval) {
        this.initialInterval = initialInterval;
    }

    public double getMultiplier() {
        return multiplier;
    }

    public void setMultiplier(double multiplier) {
        this.multiplier = multiplier;
    }

    public Duration getMaxInterval() {
        return maxInterval;
    }

    public void setMaxInterval(Duration maxInterval) {
        this.maxInterval = maxInterval;
    }
}
