package com.ahmetkeles.orderservice;

import org.springframework.jdbc.core.JdbcTemplate;

import java.math.BigDecimal;
import java.util.UUID;

public final class TestCatalog {

    private TestCatalog() {
    }

    public static UUID addProduct(
            JdbcTemplate jdbcTemplate, String price, String currency) {
        UUID productId = UUID.randomUUID();
        jdbcTemplate.update(
                "INSERT INTO products (id, name, price, currency) VALUES (?, ?, ?, ?)",
                productId, "Product " + productId, new BigDecimal(price), currency);
        return productId;
    }
}
