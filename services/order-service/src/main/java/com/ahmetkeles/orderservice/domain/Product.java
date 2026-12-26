package com.ahmetkeles.orderservice.domain;

import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.Table;

import java.math.BigDecimal;
import java.util.UUID;

@Entity
@Table(name = "products")
public class Product {

    @Id
    private UUID id;

    private String name;

    private BigDecimal price;

    private String currency;

    protected Product() {
    }

    public Product(UUID id, String name, BigDecimal price, String currency) {
        if (id == null) {
            throw new IllegalArgumentException("id is required");
        }

        if (name == null || name.isBlank()) {
            throw new IllegalArgumentException("name is required");
        }

        if (price == null || price.signum() < 0) {
            throw new IllegalArgumentException(
                    "price must be greater than or equal to 0");
        }

        if (currency == null || currency.isBlank()) {
            throw new IllegalArgumentException("currency is required");
        }

        this.id = id;
        this.name = name;
        this.price = price;
        this.currency = currency;
    }

    public UUID getId() {
        return id;
    }

    public String getName() {
        return name;
    }

    public BigDecimal getPrice() {
        return price;
    }

    public String getCurrency() {
        return currency;
    }
}
