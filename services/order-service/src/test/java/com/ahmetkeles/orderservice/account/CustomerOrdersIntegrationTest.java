package com.ahmetkeles.orderservice.account;

import org.junit.jupiter.api.Test;
import tools.jackson.databind.JsonNode;

import java.util.List;
import java.util.UUID;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

class CustomerOrdersIntegrationTest extends AccountIntegrationTest {

    @Test
    void anOrderPlacedWhileLoggedInBelongsToTheCustomer() {
        String email = newEmail();
        Visitor customer = customer(email);

        UUID order = submittedOrder(customer);

        assertEquals(accountId(email), ownerOf(order));
        assertEquals(List.of(order), listOf(customer));
    }

    @Test
    void theSentCustomerIdIsIgnoredWhenLoggedIn() {
        String email = newEmail();
        Visitor customer = customer(email);

        Answer first = customer.createOrder(UUID.randomUUID());
        Answer second = customer.createOrder(UUID.randomUUID());

        assertAnswer(201, first);
        assertAnswer(201, second);
        assertEquals(accountId(email).toString(), first.text("customerId"));
        assertEquals(accountId(email).toString(), second.text("customerId"));
    }

    @Test
    void aGuestOrderBelongsToNobodyAndWorksForAnyoneWithItsId() {
        Visitor customer = customer(newEmail());
        UUID order = createdOrder(visitor());

        assertAnswer(200, visitor().addItem(order, product("5.00")));
        assertAnswer(200, customer.addItem(order, product("7.00")));
        assertAnswer(200, visitor().submit(order));

        assertAnswer(200, visitor().read(order));
        assertAnswer(200, customer.read(order));
        assertNull(ownerOf(order));
        assertEquals(List.of(), listOf(customer));
    }

    @Test
    void aGuestCannotPutAnOrderInSomeonesAccount() {
        String email = newEmail();
        Visitor customer = customer(email);

        UUID order = submittedOrder(visitor(), accountId(email));

        assertNull(ownerOf(order));
        assertEquals(List.of(), listOf(customer));
    }

    @Test
    void theListHasOnlyTheCustomersOwnSubmittedOrdersNewestFirst() {
        Visitor customer = customer(newEmail());
        Visitor other = customer(newEmail());
        UUID first = submittedOrder(customer);
        UUID othersOrder = submittedOrder(other);
        UUID second = submittedOrder(customer);
        createdOrder(customer);
        UUID third = submittedOrder(customer);

        assertEquals(List.of(third, second, first), listOf(customer));
        assertEquals(List.of(othersOrder), listOf(other));
    }

    @Test
    void aGuestHasNoOrderList() {
        assertRefused(401, "not_logged_in", visitor().orders());
    }

    @Test
    void aGuestCannotFindACustomersOrder() {
        assertCannotFindTheOrderOf(customer(newEmail()), visitor());
    }

    @Test
    void anotherCustomerCannotFindACustomersOrder() {
        assertCannotFindTheOrderOf(customer(newEmail()), customer(newEmail()));
    }

    @Test
    void afterLogoutTheCustomerCannotFindTheOrder() {
        String email = newEmail();
        Visitor customer = customer(email);
        Visitor sameCustomerElsewhere = visitor();
        assertAnswer(200, sameCustomerElsewhere.logIn(email, PASSWORD));
        assertAnswer(204, sameCustomerElsewhere.logOut());

        assertCannotFindTheOrderOf(customer, sameCustomerElsewhere);
    }

    @Test
    void aGuestOrderStaysAGuestOrderAfterLogin() {
        String email = newEmail();
        signUp(email);
        Visitor visitor = visitor();
        UUID order = createdOrder(visitor);
        assertAnswer(200, visitor.logIn(email, PASSWORD));

        assertAnswer(200, visitor.addItem(order, product("5.00")));
        assertAnswer(200, visitor.submit(order));

        assertNull(ownerOf(order));
        assertEquals(List.of(), listOf(visitor));
    }

    private void assertCannotFindTheOrderOf(Visitor owner, Visitor outsider) {
        UUID product = product("5.00");
        UUID unknown = UUID.randomUUID();
        UUID order = createdOrder(owner);
        assertAnswer(200, owner.addItem(order, product));
        assertAnswer(200, owner.read(order));
        List<?> before = stored(order);

        assertRefused(404, "not_found", outsider.read(order));
        assertEquals(outsider.read(unknown), outsider.read(order));
        assertEquals(outsider.addItem(unknown, product), outsider.addItem(order, product));
        assertEquals(outsider.submit(unknown), outsider.submit(order));

        assertEquals(before, stored(order));
        assertAnswer(200, owner.submit(order));
    }

    private UUID createdOrder(Visitor visitor) {
        return createdOrder(visitor, UUID.randomUUID());
    }

    private UUID createdOrder(Visitor visitor, UUID customerId) {
        Answer answer = visitor.createOrder(customerId);
        assertAnswer(201, answer);
        return UUID.fromString(answer.text("id"));
    }

    private UUID submittedOrder(Visitor visitor) {
        return submittedOrder(visitor, UUID.randomUUID());
    }

    private UUID submittedOrder(Visitor visitor, UUID customerId) {
        UUID order = createdOrder(visitor, customerId);
        assertAnswer(200, visitor.addItem(order, product("5.00")));
        assertAnswer(200, visitor.submit(order));
        return order;
    }

    private static List<UUID> listOf(Visitor customer) {
        Answer answer = customer.orders();
        assertAnswer(200, answer);
        assertTrue(answer.json().isArray(), answer.body());
        return answer.json().valueStream()
                .map((JsonNode order) -> UUID.fromString(order.path("id").stringValue()))
                .toList();
    }

    private UUID ownerOf(UUID order) {
        return database.queryForObject(
                "SELECT account_id FROM orders WHERE id = ?", UUID.class, order);
    }

    private List<?> stored(UUID order) {
        return List.of(
                database.queryForList("SELECT * FROM orders WHERE id = ?", order),
                database.queryForList("SELECT * FROM order_items WHERE order_id = ?", order));
    }
}
