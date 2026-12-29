package com.ahmetkeles.orderservice.account;

import com.ahmetkeles.orderservice.PostgreSQLIntegrationTest;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.jdbc.core.JdbcTemplate;

import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.Callable;
import java.util.concurrent.CyclicBarrier;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
abstract class AccountIntegrationTest extends PostgreSQLIntegrationTest {

    static final String PASSWORD = "violet kettle on the roof";
    static final String WRONG_PASSWORD = "purple kettle on the roof";

    @LocalServerPort
    private int port;

    @Autowired
    JdbcTemplate database;

    String shop() {
        return "http://localhost:" + port;
    }

    Visitor visitor() {
        return Visitor.onThePageOf(shop());
    }

    Visitor customer(String email) {
        Visitor visitor = visitor();
        signUp(email);
        assertAnswer(200, visitor.logIn(email, PASSWORD));
        assertEquals(email, visitor.session().text("email"));
        return visitor;
    }

    void signUp(String email) {
        assertAnswer(201, visitor().signUp(email, PASSWORD));
    }

    static String newEmail() {
        return "customer-" + UUID.randomUUID() + "@example.com";
    }

    static void assertAnswer(int status, Answer answer) {
        assertEquals(status, answer.status(), answer.body());
    }

    static void assertRefused(int status, String error, Answer answer) {
        assertAnswer(status, answer);
        assertEquals(error, answer.text("error"));
    }

    static void assertLoggedOut(Visitor visitor) {
        Answer session = visitor.session();
        assertAnswer(200, session);
        assertTrue(session.json().path("email").isNull(), session.body());
    }

    int accounts(String email) {
        return database.queryForObject(
                "SELECT count(*) FROM accounts WHERE lower(email) = lower(?)", Integer.class, email);
    }

    UUID accountId(String email) {
        return database.queryForObject("SELECT id FROM accounts WHERE email = ?", UUID.class, email);
    }

    String passwordHash(String email) {
        return database.queryForObject(
                "SELECT password_hash FROM accounts WHERE email = ?", String.class, email);
    }

    void letTimePassSinceTheLastVisit(Duration time) {
        int moved = database.update("""
                UPDATE spring_session
                SET creation_time = creation_time - ?,
                    last_access_time = last_access_time - ?,
                    expiry_time = expiry_time - ?
                """, time.toMillis(), time.toMillis(), time.toMillis());
        assertTrue(moved > 0, "no session is stored in the database");
    }

    void letTimePassSinceTheLogin(Duration time) {
        int moved = database.update(
                "UPDATE spring_session SET creation_time = creation_time - ?", time.toMillis());
        assertTrue(moved > 0, "no session is stored in the database");
    }

    static List<Answer> atTheSameTime(int calls, Callable<Answer> call) throws Exception {
        CyclicBarrier start = new CyclicBarrier(calls);
        try (ExecutorService threads = Executors.newFixedThreadPool(calls)) {
            List<Future<Answer>> running = new ArrayList<>();
            for (int i = 0; i < calls; i++) {
                running.add(threads.submit(() -> {
                    start.await();
                    return call.call();
                }));
            }
            List<Answer> answers = new ArrayList<>();
            for (Future<Answer> answer : running) {
                answers.add(answer.get());
            }
            return answers;
        }
    }
}
