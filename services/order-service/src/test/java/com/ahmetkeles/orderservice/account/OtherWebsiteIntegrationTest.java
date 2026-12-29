package com.ahmetkeles.orderservice.account;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.MethodSource;

import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.stream.Collectors;
import java.util.stream.Stream;

import static org.junit.jupiter.api.Assertions.assertEquals;

class OtherWebsiteIntegrationTest extends AccountIntegrationTest {

    static Stream<Map<String, String>> otherWebsites() {
        return Stream.of(
                Map.of("Origin", "https://other.example.com"),
                Map.of("Origin", "http://localhost:1"),
                Map.of("Origin", "null"),
                Map.of("Sec-Fetch-Site", "cross-site"),
                Map.of("Sec-Fetch-Site", "same-site"));
    }

    static Stream<Map<String, String>> otherWebsitesAndUnknownSenders() {
        return Stream.concat(otherWebsites(), Stream.of(Map.of()));
    }

    @ParameterizedTest
    @MethodSource("otherWebsitesAndUnknownSenders")
    void anotherWebsiteCannotUseTheCustomersSession(Map<String, String> website) {
        String email = newEmail();
        String newAccount = newEmail();
        Visitor customer = customer(email);
        UUID product = product("5.00");
        UUID order = UUID.fromString(customer.createOrder(UUID.randomUUID()).text("id"));
        assertAnswer(200, customer.addItem(order, product));
        List<?> before = storedOrders();
        Visitor attacked = customer.sending(website);

        assertAnswer(403, attacked.createOrder(UUID.randomUUID()));
        assertAnswer(403, attacked.addItem(order, product));
        assertAnswer(403, attacked.submit(order));
        assertAnswer(403, attacked.signUp(newAccount, PASSWORD));
        assertAnswer(403, attacked.logIn(email, PASSWORD));
        assertAnswer(403, attacked.logOut());

        assertEquals(before, storedOrders());
        assertEquals(0, accounts(newAccount));
        assertEquals(email, customer.session().text("email"));
    }

    @ParameterizedTest
    @MethodSource("otherWebsites")
    void anotherWebsiteCannotSignUpLogInOrOrderForAGuest(Map<String, String> website) {
        String email = newEmail();
        String newAccount = newEmail();
        signUp(email);
        List<?> before = storedOrders();
        Visitor guest = visitor().sending(website);

        Answer login = guest.logIn(email, PASSWORD);

        assertAnswer(403, login);
        assertEquals(List.of(), login.cookies());
        assertAnswer(403, guest.signUp(newAccount, PASSWORD));
        assertAnswer(403, guest.createOrder(UUID.randomUUID()));
        assertEquals(0, accounts(newAccount));
        assertEquals(before, storedOrders());
    }

    static Stream<Map<String, String>> theShopItself() {
        return Stream.of(
                Map.of("Sec-Fetch-Site", "same-origin"),
                Map.of("Origin", "the shop"),
                Map.of("Origin", "the shop", "Sec-Fetch-Site", "same-origin"));
    }

    @ParameterizedTest
    @MethodSource("theShopItself")
    void theShopsOwnPageIsAllowed(Map<String, String> headers) {
        Map<String, String> website = headers.entrySet().stream().collect(
                Collectors.toMap(Map.Entry::getKey,
                        header -> header.getValue().replace("the shop", shop())));
        String email = newEmail();
        Visitor visitor = visitor().sending(website);

        assertAnswer(201, visitor.signUp(email, PASSWORD));
        assertAnswer(200, visitor.logIn(email, PASSWORD));
        assertAnswer(201, visitor.createOrder(UUID.randomUUID()));
        assertAnswer(204, visitor.logOut());
    }

    @Test
    void aGuestCanOrderWithCurl() {
        Visitor curl = visitor().sending(Map.of());

        Answer created = curl.createOrder(UUID.randomUUID());
        assertAnswer(201, created);
        UUID order = UUID.fromString(created.text("id"));
        assertAnswer(200, curl.addItem(order, product("5.00")));
        assertAnswer(200, curl.submit(order));
        assertAnswer(200, curl.read(order));
    }

    private List<?> storedOrders() {
        return List.of(
                database.queryForList("SELECT * FROM orders ORDER BY id"),
                database.queryForList("SELECT * FROM order_items ORDER BY id"));
    }
}
