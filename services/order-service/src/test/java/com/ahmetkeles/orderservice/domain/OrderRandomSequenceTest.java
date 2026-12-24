package com.ahmetkeles.orderservice.domain;

import org.junit.jupiter.api.Test;

import java.math.BigDecimal;
import java.util.List;
import java.util.Random;
import java.util.UUID;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

/** Plays thousands of random event orders, with repeats, and checks rules that must always hold. */
class OrderRandomSequenceTest {

    @Test
    void everyEventOrderKeepsTheRules() {
        for (int seed = 0; seed < 5_000; seed++) {
            play(seed);
        }
    }

    private static void play(int seed) {
        Random random = new Random(seed);
        Order order = new Order(UUID.randomUUID(), "USD");
        int confirmations = 0;
        int cancellations = 0;

        for (int step = 0; step < 40; step++) {
            String where = "seed " + seed + ", step " + step;
            OrderStatus status = order.getStatus();
            PaymentStatus payment = order.getPaymentStatus();
            boolean submitted = order.isSubmitted();
            int itemCount = order.getItems().size();

            switch (random.nextInt(8)) {
                case 0, 1 -> {
                    try {
                        order.addItem(UUID.randomUUID(), 1 + random.nextInt(3),
                                new BigDecimal(1 + random.nextInt(50)));
                    } catch (OrderNotModifiableException rejected) {
                        assertTrue(submitted || status != OrderStatus.PENDING, where);
                    }
                }
                case 2 -> {
                    try {
                        if (order.submit() && order.getStatus() == OrderStatus.CONFIRMED) {
                            confirmations++;
                        }
                    } catch (OrderNotModifiableException | EmptyOrderSubmissionException rejected) {
                        assertTrue(itemCount == 0 || status == OrderStatus.CANCELLED, where);
                    }
                }
                case 3, 4, 5 -> {
                    if (order.markItemReserved(anyItem(order, random))) {
                        confirmations++;
                    }
                }
                case 6 -> {
                    if (random.nextInt(4) == 0 && order.cancel()) {
                        cancellations++;
                    }
                }
                default -> {
                    if (random.nextBoolean()) {
                        order.completePayment();
                    } else if (order.failPayment() && order.cancelForFailedPayment()) {
                        cancellations++;
                    }
                }
            }

            assertTrue(confirmations <= 1, where + ": ORDER_CONFIRMED would be sent twice");
            assertTrue(cancellations <= 1, where + ": ORDER_CANCELLED would be sent twice");
            assertEquals(total(order), order.getTotalAmount(), where);

            if (submitted) {
                assertEquals(itemCount, order.getItems().size(), where);
            }
            if (status == OrderStatus.CANCELLED) {
                assertEquals(OrderStatus.CANCELLED, order.getStatus(), where);
            }
            if (payment == PaymentStatus.COMPLETED || payment == PaymentStatus.FAILED) {
                assertEquals(payment, order.getPaymentStatus(), where);
            }
            if (order.getStatus() == OrderStatus.CONFIRMED) {
                assertEquals(1, confirmations, where);
                assertTrue(order.isSubmitted(), where);
                assertTrue(order.getItems().stream().allMatch(OrderItem::isReserved), where);
                assertNotEquals(PaymentStatus.NOT_STARTED, order.getPaymentStatus(), where);
            }
        }
    }

    private static UUID anyItem(Order order, Random random) {
        List<OrderItem> items = order.getItems();
        return items.isEmpty() || random.nextInt(10) == 0
                ? UUID.randomUUID()
                : items.get(random.nextInt(items.size())).getId();
    }

    private static BigDecimal total(Order order) {
        return order.getItems().stream()
                .map(OrderItem::subtotal)
                .reduce(BigDecimal.ZERO, BigDecimal::add);
    }
}
