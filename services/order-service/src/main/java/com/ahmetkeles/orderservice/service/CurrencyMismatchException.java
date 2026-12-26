package com.ahmetkeles.orderservice.service;

import java.util.UUID;

public class CurrencyMismatchException extends RuntimeException {

    public CurrencyMismatchException(UUID orderId, UUID productId) {
        super("Product " + productId + " is not sold in the currency of order " + orderId);
    }
}
