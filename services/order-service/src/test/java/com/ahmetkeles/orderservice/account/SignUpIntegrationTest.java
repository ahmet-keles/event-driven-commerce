package com.ahmetkeles.orderservice.account;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.junit.jupiter.params.provider.ValueSource;

import java.util.List;
import java.util.UUID;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

class SignUpIntegrationTest extends AccountIntegrationTest {

    private static final String ARGON2ID_19_MIB_2_ROUNDS_1_LANE =
            "(\\{[^}]+})?\\$argon2id\\$v=19\\$m=19456,t=2,p=1\\$[^$]+\\$[^$]+";

    @Test
    void signUpCreatesAnAccountAndDoesNotLogIn() {
        String email = newEmail();
        Visitor visitor = visitor();

        Answer answer = visitor.signUp(email, PASSWORD);

        assertAnswer(201, answer);
        assertEquals(email, answer.text("email"));
        assertEquals(List.of(), answer.cookies());
        assertEquals(1, accounts(email));
        assertLoggedOut(visitor);
    }

    @Test
    void databaseHasAnArgon2idHashAndNotThePassword() {
        String email = newEmail();
        signUp(email);

        String hash = passwordHash(email);
        String row = database.queryForObject(
                "SELECT accounts::text FROM accounts WHERE email = ?", String.class, email);

        assertTrue(hash.matches(ARGON2ID_19_MIB_2_ROUNDS_1_LANE), hash);
        assertFalse(row.contains(PASSWORD), row);
    }

    @Test
    void samePasswordOnTwoAccountsGivesDifferentHashes() {
        String first = newEmail();
        String second = newEmail();
        signUp(first);
        signUp(second);

        assertNotEquals(passwordHash(first), passwordHash(second));
    }

    @Test
    void takenEmailIsRefusedHoweverItIsWritten() {
        String email = newEmail();
        signUp(email);

        for (String written : List.of(
                email, email.replace("customer", "CUSTOMER"), "  " + email + "  ")) {
            assertRefused(409, "email_taken", visitor().signUp(written, PASSWORD));
        }
        assertEquals(1, accounts(email));
    }

    @Test
    void twoSignUpsAtTheSameTimeGiveOneAccount() throws Exception {
        String email = newEmail();

        List<Answer> answers = atTheSameTime(2, () -> visitor().signUp(email, PASSWORD));

        assertEquals(List.of(201, 409), answers.stream().map(Answer::status).sorted().toList());
        assertEquals(1, accounts(email));
    }

    @ParameterizedTest
    @CsvSource({
            "a, 14, 400", "a, 15, 201", "a, 128, 201", "a, 129, 400",
            "🔑, 14, 400", "🔑, 15, 201", "🔑, 128, 201", "🔑, 129, 400",
    })
    void passwordHas15To128Characters(String character, int length, int status) {
        String email = newEmail();

        Answer answer = visitor().signUp(email, character.repeat(length));

        assertAnswer(status, answer);
        assertEquals(status == 201 ? 1 : 0, accounts(email));
    }

    @Test
    void passwordIsKeptExactlyAsTyped() {
        String email = newEmail();
        String password = "  Kahve çöreği と 東京  ";
        assertAnswer(201, visitor().signUp(email, password));

        assertAnswer(200, visitor().logIn(email, password));
        assertRefused(401, "login_failed", visitor().logIn(email, password.strip()));
    }

    @ParameterizedTest
    @ValueSource(strings = {
            "{}",
            "{\"password\":\"violet kettle on the roof\"}",
            "{\"email\":null,\"password\":\"violet kettle on the roof\"}",
            "{\"email\":\"  \",\"password\":\"violet kettle on the roof\"}",
            "{\"email\":\"not-an-email\",\"password\":\"violet kettle on the roof\"}",
            "{\"email\":\"nobody@example.com\"}",
            "{\"email\":\"nobody@example.com\",\"password\":null}",
            "{\"email\":\"nobody@example.com\",\"password\":\"\"}",
    })
    void missingOrInvalidEmailOrPasswordIsRefused(String body) {
        assertRefused(400, "validation_error", visitor().signUp(body));
        assertEquals(0, accounts("nobody@example.com"));
    }

    @Test
    void anEmailOf254CharactersWorksEverywhere() {
        String email = emailOfLength(254);

        Visitor customer = customer(email);

        assertEquals(1, accounts(email));
        assertAnswer(200, customer.orders());
    }

    @Test
    void anEmailOf255CharactersIsRefused() {
        String email = emailOfLength(255);

        assertRefused(400, "validation_error", visitor().signUp(email, PASSWORD));
        assertEquals(0, accounts(email));
    }

    @Test
    void refusalsNeverRepeatThePassword() {
        String email = newEmail();
        signUp(email);
        String tooShort = "short kettle";
        String tooLong = "long kettle ".repeat(11);

        Answer taken = visitor().signUp(email, PASSWORD);
        Answer invalidEmail = visitor().signUp("not-an-email", PASSWORD);
        Answer shortPassword = visitor().signUp(newEmail(), tooShort);
        Answer longPassword = visitor().signUp(newEmail(), tooLong);
        Answer failedLogin = visitor().logIn(email, WRONG_PASSWORD);

        assertRefused(409, "email_taken", taken);
        assertRefused(400, "validation_error", invalidEmail);
        assertRefused(400, "validation_error", shortPassword);
        assertRefused(400, "validation_error", longPassword);
        assertRefused(401, "login_failed", failedLogin);
        for (Answer answer : List.of(taken, invalidEmail, shortPassword, longPassword, failedLogin)) {
            assertFalse(answer.body().contains("kettle"), answer.body());
        }
    }

    private static String emailOfLength(int length) {
        String name = (UUID.randomUUID() + "-" + "n".repeat(64)).substring(0, 64);
        String start = name + "@" + "a".repeat(63) + "." + "b".repeat(63) + ".";
        String end = ".example.com";
        String email = start + "c".repeat(length - start.length() - end.length()) + end;
        assertEquals(length, email.length());
        return email;
    }
}
