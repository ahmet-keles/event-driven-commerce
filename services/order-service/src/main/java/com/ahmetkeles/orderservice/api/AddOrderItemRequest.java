package com.ahmetkeles.orderservice.api;

import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Positive;

import java.util.UUID;

public record AddOrderItemRequest(
        @NotNull UUID productId,
        @Positive int quantity
) {
}
