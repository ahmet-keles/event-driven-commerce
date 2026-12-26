package com.ahmetkeles.orderservice.repository;

import com.ahmetkeles.orderservice.domain.Product;
import org.springframework.data.jpa.repository.JpaRepository;

import java.util.List;
import java.util.UUID;

public interface ProductRepository extends JpaRepository<Product, UUID> {

    List<Product> findAllByOrderByNameAscIdAsc();
}
