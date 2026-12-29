package com.ahmetkeles.orderservice.account;

import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Component;

@Component
public class LoginThrottle {

    private final JdbcClient database;

    LoginThrottle(JdbcClient database) {
        this.database = database;
    }

    boolean allowTry(String email) {
        return database.sql("""
                        INSERT INTO login_throttle AS throttle (email, failed_attempts)
                        VALUES (?, 1)
                        ON CONFLICT (email) DO UPDATE SET
                            failed_attempts = CASE
                                WHEN throttle.blocked_until IS NULL THEN throttle.failed_attempts + 1
                                ELSE 1
                            END,
                            blocked_until = CASE
                                WHEN throttle.blocked_until IS NULL AND throttle.failed_attempts >= 9
                                    THEN now() + interval '15 minutes'
                            END,
                            last_attempt_at = now()
                        WHERE throttle.blocked_until IS NULL OR throttle.blocked_until <= now()
                        """)
                .param(email)
                .update() == 1;
    }

    void reset(String email) {
        database.sql("DELETE FROM login_throttle WHERE email = ?").param(email).update();
    }

    public int deleteStale() {
        return database.sql("DELETE FROM login_throttle WHERE last_attempt_at < now() - interval '1 hour'")
                .update();
    }
}
