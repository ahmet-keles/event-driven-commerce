package com.ahmetkeles.orderservice.account;

import org.junit.jupiter.api.Test;

import java.util.ArrayList;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

class LoginIntegrationTest extends AccountIntegrationTest {

    @Test
    void rightPasswordLogsIn() {
        String email = newEmail();
        signUp(email);
        Visitor visitor = visitor();

        Answer answer = visitor.logIn(email, PASSWORD);

        assertAnswer(200, answer);
        assertEquals(email, answer.text("email"));
        assertFalse(answer.cookies().isEmpty(), "no cookie was sent");
        assertEquals(email, visitor.session().text("email"));
    }

    @Test
    void wrongPasswordAndUnknownEmailGetTheSameAnswer() {
        String email = newEmail();
        signUp(email);

        Answer wrongPassword = visitor().logIn(email, WRONG_PASSWORD);
        Answer unknownEmail = visitor().logIn(newEmail(), WRONG_PASSWORD);

        assertRefused(401, "login_failed", wrongPassword);
        assertEquals(wrongPassword, unknownEmail);
    }

    @Test
    void unknownEmailTakesAboutAsLongAsAWrongPassword() {
        List<Long> wrongPassword = new ArrayList<>();
        List<Long> unknownEmail = new ArrayList<>();
        for (int i = 0; i < 9; i++) {
            String email = newEmail();
            signUp(email);
            wrongPassword.add(timeOfFailedLogin(email));
            unknownEmail.add(timeOfFailedLogin(newEmail()));
        }

        long wrong = median(wrongPassword);
        long unknown = median(unknownEmail);
        assertTrue(unknown >= wrong / 2,
                "unknown email: %d ns, wrong password: %d ns".formatted(unknown, wrong));
    }

    @Test
    void tenWrongPasswordsBlockTheEmailFor15Minutes() {
        String email = newEmail();
        signUp(email);

        failToLogIn(email, 10);

        assertRefused(429, "too_many_attempts", visitor().logIn(email, WRONG_PASSWORD));
        assertRefused(429, "too_many_attempts", visitor().logIn(email, PASSWORD));
        assertBlockedForAbout15Minutes(email);
    }

    @Test
    void anUnknownEmailIsBlockedInTheSameWay() {
        String email = newEmail();

        failToLogIn(email, 10);

        assertRefused(429, "too_many_attempts", visitor().logIn(email, WRONG_PASSWORD));
        assertBlockedForAbout15Minutes(email);
    }

    @Test
    void writingTheEmailDifferentlyGivesNoExtraTries() {
        String email = newEmail();
        signUp(email);

        failToLogIn(email, 5);
        failToLogIn(email.replace("customer", "Customer"), 5);

        assertRefused(429, "too_many_attempts", visitor().logIn(email, PASSWORD));
    }

    @Test
    void aBlockedEmailDoesNotBlockAnotherOne() {
        String blocked = newEmail();
        String other = newEmail();
        signUp(blocked);
        signUp(other);

        failToLogIn(blocked, 10);

        assertRefused(429, "too_many_attempts", visitor().logIn(blocked, PASSWORD));
        assertAnswer(200, visitor().logIn(other, PASSWORD));
    }

    @Test
    void after15MinutesTheTriesStartAgain() {
        String email = newEmail();
        signUp(email);
        failToLogIn(email, 10);
        assertRefused(429, "too_many_attempts", visitor().logIn(email, PASSWORD));

        database.update(
                "UPDATE login_throttle SET blocked_until = now() - interval '1 second' WHERE email = ?",
                email);

        failToLogIn(email, 1);
        assertAnswer(200, visitor().logIn(email, PASSWORD));
    }

    @Test
    void aSuccessfulLoginResetsTheCount() {
        String email = newEmail();
        signUp(email);

        failToLogIn(email, 9);
        assertAnswer(200, visitor().logIn(email, PASSWORD));
        failToLogIn(email, 9);

        assertAnswer(200, visitor().logIn(email, PASSWORD));
    }

    @Test
    void manyTriesAtTheSameTimeDoNotGetPastTheLimit() throws Exception {
        String email = newEmail();
        signUp(email);

        List<Integer> statuses = atTheSameTime(25, () -> visitor().logIn(email, WRONG_PASSWORD))
                .stream().map(Answer::status).toList();

        long tried = statuses.stream().filter(status -> status == 401).count();
        long blocked = statuses.stream().filter(status -> status == 429).count();
        assertTrue(tried >= 1 && tried <= 10, statuses.toString());
        assertEquals(25, tried + blocked, statuses.toString());
    }

    private void failToLogIn(String email, int times) {
        for (int i = 0; i < times; i++) {
            assertRefused(401, "login_failed", visitor().logIn(email, WRONG_PASSWORD));
        }
    }

    private void assertBlockedForAbout15Minutes(String email) {
        Integer seconds = database.queryForObject(
                "SELECT extract(epoch FROM blocked_until - now())::int FROM login_throttle WHERE email = ?",
                Integer.class, email);
        assertTrue(seconds > 14 * 60 && seconds <= 15 * 60, "blocked for " + seconds + " seconds");
    }

    private long timeOfFailedLogin(String email) {
        long start = System.nanoTime();
        Answer answer = visitor().logIn(email, WRONG_PASSWORD);
        long time = System.nanoTime() - start;
        assertRefused(401, "login_failed", answer);
        return time;
    }

    private static long median(List<Long> times) {
        return times.stream().sorted().toList().get(times.size() / 2);
    }
}
