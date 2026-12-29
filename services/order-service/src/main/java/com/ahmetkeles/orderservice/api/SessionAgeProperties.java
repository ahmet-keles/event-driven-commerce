package com.ahmetkeles.orderservice.api;

import jakarta.validation.constraints.NotNull;
import org.hibernate.validator.constraints.time.DurationMin;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.validation.annotation.Validated;

import java.time.Duration;

@Validated
@ConfigurationProperties("app.session")
record SessionAgeProperties(@NotNull @DurationMin(minutes = 1) Duration maxAge) {
}
