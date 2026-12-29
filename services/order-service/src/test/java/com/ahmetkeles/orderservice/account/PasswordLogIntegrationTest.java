package com.ahmetkeles.orderservice.account;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.slf4j.LoggerFactory;
import org.springframework.boot.test.system.CapturedOutput;
import org.springframework.boot.test.system.OutputCaptureExtension;

import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

@ExtendWith(OutputCaptureExtension.class)
class PasswordLogIntegrationTest extends AccountIntegrationTest {

    @Test
    void theLogHasNoPasswordHashOrSessionCookie(CapturedOutput log) {
        String email = newEmail();
        String password = "marmaladelanternriver";
        String wrongPassword = "marmaladelanternocean";
        String tooShort = "marmalade";
        Visitor visitor = visitor();

        assertAnswer(201, visitor.signUp(email, password));
        assertAnswer(409, visitor.signUp(email, password));
        assertAnswer(400, visitor.signUp(newEmail(), tooShort));
        assertAnswer(401, visitor.logIn(email, wrongPassword));
        assertAnswer(200, visitor.logIn(email, password));
        for (String malformed : List.of(
                "{\"password\":\"" + password,
                "{\"password\":" + password + "}",
                "{\"password\":{\"" + password + "\":1}}",
                password)) {
            assertAnswer(400, visitor.signUp(malformed));
            assertAnswer(400, visitor.logIn(malformed));
        }
        assertEquals(email, visitor.session().text("email"));
        LoggerFactory.getLogger(getClass()).warn("end of the captured log");

        assertTrue(log.getAll().contains("end of the captured log"), "the log was not captured");
        assertNotLogged(log, "marmalade", "a password");
        assertNotLogged(log, passwordHash(email), "the hash");
        assertNotLogged(log, "$argon2id$", "a hash");
        for (String cookie : visitor.cookies().values()) {
            assertNotLogged(log, cookie, "the session cookie");
        }
        for (String id : database.queryForList("SELECT session_id FROM spring_session", String.class)) {
            assertNotLogged(log, id.strip(), "a session id");
        }
    }

    private static void assertNotLogged(CapturedOutput log, String secret, String name) {
        assertFalse(log.getAll().contains(secret), "the log contains " + name);
    }
}
