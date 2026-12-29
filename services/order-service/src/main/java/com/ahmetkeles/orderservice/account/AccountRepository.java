package com.ahmetkeles.orderservice.account;

import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Repository;

import java.util.Optional;
import java.util.UUID;

@Repository
class AccountRepository {

    private final JdbcClient database;

    AccountRepository(JdbcClient database) {
        this.database = database;
    }

    boolean create(String email, String passwordHash) {
        return database.sql("""
                        INSERT INTO accounts (id, email, password_hash)
                        VALUES (?, ?, ?)
                        ON CONFLICT (email) DO NOTHING
                        """)
                .params(UUID.randomUUID(), email, passwordHash)
                .update() == 1;
    }

    Optional<StoredLogin> findLogin(String email) {
        return database.sql("SELECT id, password_hash FROM accounts WHERE email = ?")
                .param(email)
                .query((row, number) -> new StoredLogin(
                        row.getObject("id", UUID.class), row.getString("password_hash")))
                .optional();
    }

    Optional<String> findEmail(UUID accountId) {
        return database.sql("SELECT email FROM accounts WHERE id = ?")
                .param(accountId)
                .query(String.class)
                .optional();
    }

    record StoredLogin(UUID accountId, String passwordHash) {

        @Override
        public String toString() {
            return "StoredLogin[accountId=" + accountId + "]";
        }
    }
}
