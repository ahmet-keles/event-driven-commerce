package com.ahmetkeles.orderservice.api;

import jakarta.validation.constraints.Digits;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Positive;
import tools.jackson.databind.annotation.JsonDeserialize;

import java.math.BigDecimal;
import java.util.UUID;

public record AddOrderItemRequest(
        @NotNull UUID productId,
        @Positive @Digits(integer = 10, fraction = 0)
        @JsonDeserialize(using = QuantityDeserializer.class) BigDecimal quantity
) {
}
