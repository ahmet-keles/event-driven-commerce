package com.ahmetkeles.orderservice.api;

import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.validation.annotation.Validated;

@Validated
@ConfigurationProperties("app.website")
record WebsiteProperties(
        @NotNull @Pattern(regexp = "(https?://[^/\\s]+)?") String publicOrigin
) {
}
