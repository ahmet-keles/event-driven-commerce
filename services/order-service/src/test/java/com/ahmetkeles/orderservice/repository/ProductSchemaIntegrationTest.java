package com.ahmetkeles.orderservice.repository;

import com.ahmetkeles.orderservice.PostgreSQLIntegrationTest;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.jdbc.core.JdbcTemplate;

import java.math.BigDecimal;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

class ProductSchemaIntegrationTest extends PostgreSQLIntegrationTest {

    @Autowired
    private JdbcTemplate jdbcTemplate;

    @BeforeEach
    void clearProducts() {
        jdbcTemplate.update("DELETE FROM products");
    }

    @Test
    void wellFormedProductIsStoredUnchanged() {
        UUID id = UUID.randomUUID();
        insertProduct(Map.of("id", id, "name", "Desk lamp",
                "price", new BigDecimal("39.90"), "currency", "EUR"));

        Map<String, Object> row = jdbcTemplate.queryForMap(
                "SELECT id, name, price, currency FROM products");

        assertEquals(Map.of("id", id, "name", "Desk lamp",
                "price", new BigDecimal("39.90"), "currency", "EUR"), row);
    }

    @Test
    void freeProductIsAccepted() {
        insertProduct(Map.of("price", new BigDecimal("0.00")));

        assertEquals(1, productCount());
    }

    @Test
    void priceIsNumericWithTwoDecimals() {
        Map<String, Object> column = jdbcTemplate.queryForMap("""
                SELECT data_type, numeric_precision, numeric_scale
                FROM information_schema.columns
                WHERE table_schema = 'public'
                  AND table_name = 'products' AND column_name = 'price'
                """);

        assertEquals("numeric", column.get("data_type"));
        assertEquals(38, column.get("numeric_precision"));
        assertEquals(2, column.get("numeric_scale"));
    }

    @Test
    void everyProductColumnRejectsNull() {
        for (String column : List.of("id", "name", "price", "currency")) {
            Map<String, Object> overrides = new HashMap<>();
            overrides.put(column, null);

            assertThrows(DataIntegrityViolationException.class,
                    () -> insertProduct(overrides),
                    "NULL " + column + " must be rejected");
        }
    }

    @Test
    void negativePriceIsRejected() {
        assertThrows(DataIntegrityViolationException.class,
                () -> insertProduct(Map.of("price", new BigDecimal("-0.01"))));
    }

    @Test
    void currencyThatIsNotThreeCapitalLettersIsRejected() {
        for (String currency : List.of("usd", "DOLLARS", "US", "U5D", "   ", "")) {
            assertThrows(DataIntegrityViolationException.class,
                    () -> insertProduct(Map.of("currency", currency)),
                    "currency '" + currency + "' must be rejected");
        }
    }

    @Test
    void duplicateProductIdIsRejected() {
        UUID id = UUID.randomUUID();
        insertProduct(Map.of("id", id));

        assertThrows(DataIntegrityViolationException.class,
                () -> insertProduct(Map.of("id", id)));
        assertEquals(1, productCount());
    }

    private int productCount() {
        return jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM products", Integer.class);
    }

    private void insertProduct(Map<String, Object> overrides) {
        Map<String, Object> row = new HashMap<>();
        row.put("id", UUID.randomUUID());
        row.put("name", "Coffee mug");
        row.put("price", new BigDecimal("8.00"));
        row.put("currency", "USD");
        row.putAll(overrides);

        jdbcTemplate.update(
                "INSERT INTO products (id, name, price, currency) VALUES (?, ?, ?, ?)",
                row.get("id"), row.get("name"), row.get("price"), row.get("currency"));
    }
}
