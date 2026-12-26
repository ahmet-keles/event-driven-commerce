package com.ahmetkeles.orderservice;

import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.testcontainers.containers.PostgreSQLContainer;

import java.util.UUID;

@SpringBootTest
public abstract class PostgreSQLIntegrationTest {

    static final PostgreSQLContainer<?> postgres =
            new PostgreSQLContainer<>("postgres:17-alpine");

    static {
        postgres.start();
    }

    @Autowired
    private JdbcTemplate catalogDatabase;

    @DynamicPropertySource
    static void databaseProperties(DynamicPropertyRegistry registry) {
        registry.add("spring.datasource.url", postgres::getJdbcUrl);
        registry.add("spring.datasource.username", postgres::getUsername);
        registry.add("spring.datasource.password", postgres::getPassword);
        registry.add("app.kafka.enabled", () -> "false");

        // Retention tests drive the purge synchronously with their own
        // RetentionJob instance; the background schedule would race them.
        registry.add("app.retention.enabled", () -> "false");
    }

    protected UUID product(String price) {
        return TestCatalog.addProduct(catalogDatabase, price, "USD");
    }

    protected UUID product(String price, String currency) {
        return TestCatalog.addProduct(catalogDatabase, price, currency);
    }
}
