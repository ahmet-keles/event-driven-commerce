package com.ahmetkeles.orderservice.account;

import com.ahmetkeles.orderservice.OrderServiceApplication;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.builder.SpringApplicationBuilder;
import org.springframework.context.ConfigurableApplicationContext;
import org.springframework.core.env.Environment;

import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.Arrays;
import java.util.Base64;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.stream.Collectors;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

class SessionIntegrationTest extends AccountIntegrationTest {

    @Autowired
    private Environment environment;

    @Test
    void sessionCookieHasTheAgreedProtections() {
        String email = newEmail();
        signUp(email);

        Answer login = visitor().logIn(email, PASSWORD);

        assertAnswer(200, login);
        assertEquals(1, login.cookies().size(), "cookies: " + login.cookies().size());
        List<String> protections = Arrays.stream(login.cookies().getFirst().split(";"))
                .skip(1).map(part -> part.strip().toLowerCase()).toList();
        assertTrue(protections.contains("httponly"), protections.toString());
        assertTrue(protections.contains("secure"), protections.toString());
        assertTrue(protections.contains("samesite=strict"), protections.toString());
        assertTrue(protections.contains("path=/"), protections.toString());
        assertFalse(protections.stream().anyMatch(part -> part.startsWith("domain")),
                protections.toString());
    }

    @Test
    void sessionAnswersWhoIsLoggedIn() {
        String email = newEmail();

        assertLoggedOut(visitor());
        assertEquals(email, customer(email).session().text("email"));
    }

    @Test
    void anIdChosenByAnAttackerIsNotUsed() {
        String email = newEmail();
        Map<String, String> chosen = customer(email).cookies().keySet().stream()
                .collect(Collectors.toMap(name -> name, name -> madeUpId()));
        Visitor victim = visitor().withCookies(chosen);

        assertAnswer(200, victim.logIn(email, PASSWORD));

        assertEquals(email, victim.session().text("email"));
        assertNotEquals(chosen, victim.cookies());
        assertLoggedOut(visitor().withCookies(chosen));
    }

    @Test
    void loggingInAgainChangesTheIdAndEndsTheOldOne() {
        String email = newEmail();
        Visitor visitor = customer(email);
        Map<String, String> before = visitor.cookies();

        assertAnswer(200, visitor.logIn(email, PASSWORD));

        assertEquals(email, visitor.session().text("email"));
        assertNotEquals(before, visitor.cookies());
        assertLoggedOut(visitor().withCookies(before));
    }

    @Test
    void logoutEndsTheSessionOnTheServer() {
        Visitor visitor = customer(newEmail());
        Map<String, String> before = visitor.cookies();

        assertAnswer(204, visitor.logOut());

        assertLoggedOut(visitor);
        assertLoggedOut(visitor().withCookies(before));
    }

    @Test
    void sessionEndsAfter24HoursWithoutAVisit() {
        String email = newEmail();
        Visitor visitor = customer(email);

        letTimePassSinceTheLastVisit(Duration.ofHours(24).minusMinutes(1));
        assertEquals(email, visitor.session().text("email"));
        letTimePassSinceTheLastVisit(Duration.ofHours(24).minusMinutes(1));
        assertEquals(email, visitor.session().text("email"));

        letTimePassSinceTheLastVisit(Duration.ofHours(24).plusMinutes(1));
        assertLoggedOut(visitor);
    }

    @Test
    void sessionEnds7DaysAfterLoginEvenWhenUsed() {
        String email = newEmail();
        Visitor visitor = customer(email);

        letTimePassSinceTheLogin(Duration.ofDays(7).minusMinutes(1));
        assertEquals(email, visitor.session().text("email"));

        letTimePassSinceTheLogin(Duration.ofMinutes(2));
        assertLoggedOut(visitor);
    }

    @Test
    void sessionStillWorksInANewlyStartedApp() {
        String email = newEmail();
        Visitor visitor = customer(email);

        try (ConfigurableApplicationContext restarted =
                     new SpringApplicationBuilder(OrderServiceApplication.class).run(
                             "--server.port=0",
                             setting("spring.datasource.url"),
                             setting("spring.datasource.username"),
                             setting("spring.datasource.password"),
                             setting("app.kafka.enabled"),
                             setting("app.retention.enabled"))) {
            String port = restarted.getEnvironment().getProperty("local.server.port");
            Visitor afterRestart =
                    Visitor.onThePageOf("http://localhost:" + port).withCookies(visitor.cookies());

            assertEquals(email, afterRestart.session().text("email"));
        }
    }

    private String setting(String name) {
        return "--" + name + "=" + environment.getRequiredProperty(name);
    }

    private static String madeUpId() {
        return Base64.getEncoder().encodeToString(
                UUID.randomUUID().toString().getBytes(StandardCharsets.UTF_8));
    }
}
