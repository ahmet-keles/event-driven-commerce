package com.ahmetkeles.orderservice.api;

import com.ahmetkeles.orderservice.PostgreSQLIntegrationTest;
import com.ahmetkeles.orderservice.domain.Order;
import com.ahmetkeles.orderservice.domain.OrderItem;
import com.ahmetkeles.orderservice.outbox.OutboxEvent;
import com.ahmetkeles.orderservice.outbox.OutboxEventRepository;
import com.ahmetkeles.orderservice.repository.OrderRepository;
import com.ahmetkeles.orderservice.service.OrderService;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.MediaType;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.ResultActions;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.Comparator;
import java.util.List;
import java.util.Set;
import java.util.UUID;
import java.util.stream.Collectors;

import static org.hamcrest.Matchers.hasSize;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

@AutoConfigureMockMvc
class ProductCatalogApiIntegrationTest extends PostgreSQLIntegrationTest {

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private ObjectMapper objectMapper;

    @Autowired
    private OrderRepository orderRepository;

    @Autowired
    private OrderService orderService;

    @Autowired
    private OutboxEventRepository outboxEventRepository;

    @Autowired
    private JdbcTemplate jdbcTemplate;

    @BeforeEach
    void clearDatabase() {
        outboxEventRepository.deleteAll();
        orderRepository.deleteAll();
        jdbcTemplate.update("DELETE FROM products");
    }

    @Test
    void listsEveryProductWithItsNamePriceAndCurrency() throws Exception {
        UUID lamp = namedProduct("Desk lamp", "39.90", "USD");
        UUID mug = namedProduct("Coffee mug", "8.00", "EUR");

        mockMvc.perform(get("/api/products"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$", hasSize(2)))
                .andExpect(jsonPath("$[?(@.id=='%s')].name", lamp).value("Desk lamp"))
                .andExpect(jsonPath("$[?(@.id=='%s')].price", lamp).value(39.90))
                .andExpect(jsonPath("$[?(@.id=='%s')].currency", lamp).value("USD"))
                .andExpect(jsonPath("$[?(@.id=='%s')].name", mug).value("Coffee mug"))
                .andExpect(jsonPath("$[?(@.id=='%s')].price", mug).value(8.00))
                .andExpect(jsonPath("$[?(@.id=='%s')].currency", mug).value("EUR"));
    }

    @Test
    void listedProductHasOnlyIdNamePriceAndCurrency() throws Exception {
        product("39.90");

        JsonNode products = body(mockMvc.perform(get("/api/products"))
                .andExpect(status().isOk()));

        assertEquals(1, products.size());
        assertEquals(Set.of("id", "name", "price", "currency"),
                Set.copyOf(products.get(0).propertyNames()));
    }

    @Test
    void listsNothingWhenTheCatalogIsEmpty() throws Exception {
        JsonNode products = body(mockMvc.perform(get("/api/products"))
                .andExpect(status().isOk()));

        assertEquals("[]", products.toString());
    }

    @Test
    void listsProductsByNameAndEqualNamesById() throws Exception {
        List<String> insertedNames = List.of(
                "Notebook", "Coffee mug", "Desk lamp", "Coffee mug", "Coffee mug");
        List<Integer> insertedIds = List.of(1, 4, 2, 3, 5);
        for (int i = 0; i < insertedNames.size(); i++) {
            jdbcTemplate.update(
                    "INSERT INTO products (id, name, price, currency) VALUES (?, ?, ?, ?)",
                    new UUID(0, insertedIds.get(i)), insertedNames.get(i),
                    new BigDecimal("8.00"), "USD");
        }

        JsonNode products = body(mockMvc.perform(get("/api/products"))
                .andExpect(status().isOk()));

        assertEquals(
                List.of("Coffee mug 3", "Coffee mug 4", "Coffee mug 5",
                        "Desk lamp 2", "Notebook 1"),
                products.valueStream()
                        .map(product -> product.get("name").asText() + " "
                                + UUID.fromString(product.get("id").asText())
                                        .getLeastSignificantBits())
                        .toList());
    }

    @Test
    void addsItemAtTheCatalogPriceFromProductIdAndQuantityOnly() throws Exception {
        UUID orderId = createOrder("USD");
        UUID lamp = product("39.90");
        UUID mug = product("8.00");

        addItem(orderId, itemRequest(lamp, 2))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items", hasSize(1)))
                .andExpect(jsonPath("$.items[0].productId").value(lamp.toString()))
                .andExpect(jsonPath("$.items[0].quantity").value(2))
                .andExpect(jsonPath("$.items[0].unitPrice").value(39.90))
                .andExpect(jsonPath("$.items[0].subtotal").value(79.80))
                .andExpect(jsonPath("$.totalAmount").value(79.80));

        addItem(orderId, itemRequest(mug, 3))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items", hasSize(2)))
                .andExpect(jsonPath("$.totalAmount").value(103.80));

        assertPrices(orderId, "103.80", "39.90", "8.00");
    }

    @Test
    void itemAddedEventCarriesTheCatalogPrice() throws Exception {
        UUID orderId = createOrder("USD");
        UUID lamp = product("39.90");

        addItem(orderId, itemRequest(lamp, 2)).andExpect(status().isOk());

        List<JsonNode> events = itemAddedPayloads(orderId);
        assertEquals(1, events.size());
        JsonNode event = events.getFirst();
        assertEquals(orderId.toString(), event.get("orderId").asText());
        assertEquals(lamp.toString(), event.get("productId").asText());
        assertEquals(2, event.get("quantity").asInt());
        assertAmount("39.90", event.get("unitPrice"));
        assertAmount("79.80", event.get("totalAmount"));
    }

    @ParameterizedTest
    @ValueSource(strings = {"0.01", "9999.99", "-1", "null", "\"free\""})
    void ignoresAUnitPriceSentByTheClient(String falsePrice) throws Exception {
        UUID orderId = createOrder("USD");
        UUID lamp = product("39.90");

        addItem(orderId, "{\"productId\":\"%s\",\"quantity\":2,\"unitPrice\":%s}"
                .formatted(lamp, falsePrice))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items[0].unitPrice").value(39.90))
                .andExpect(jsonPath("$.totalAmount").value(79.80));

        assertPrices(orderId, "79.80", "39.90");
        List<JsonNode> events = itemAddedPayloads(orderId);
        assertEquals(1, events.size());
        assertAmount("39.90", events.getFirst().get("unitPrice"));
        assertAmount("79.80", events.getFirst().get("totalAmount"));
    }

    @Test
    void refusesAnUnknownProductAndLeavesOrderAndOutboxUnchanged() throws Exception {
        UUID orderId = createOrder("USD");
        addItem(orderId, itemRequest(product("39.90"), 2)).andExpect(status().isOk());
        OrderSnapshot before = snapshot(orderId);

        addItem(orderId, itemRequest(UUID.randomUUID(), 1))
                .andExpect(status().isNotFound())
                .andExpect(jsonPath("$.status").value(404))
                .andExpect(jsonPath("$.error").value("product_not_found"));

        assertEquals(before, snapshot(orderId));
    }

    @Test
    void refusesAProductInAnotherCurrencyAndLeavesOrderAndOutboxUnchanged()
            throws Exception {
        UUID orderId = createOrder("USD");
        addItem(orderId, itemRequest(product("39.90", "USD"), 2))
                .andExpect(status().isOk());
        OrderSnapshot before = snapshot(orderId);

        addItem(orderId, itemRequest(product("8.00", "EUR"), 1))
                .andExpect(status().isConflict())
                .andExpect(jsonPath("$.status").value(409))
                .andExpect(jsonPath("$.error").value("currency_mismatch"));

        assertEquals(before, snapshot(orderId));
    }

    @Test
    void acceptsAProductInTheCurrencyOfANonDollarOrder() throws Exception {
        UUID orderId = createOrder("EUR");

        addItem(orderId, itemRequest(product("8.00", "EUR"), 1))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.currency").value("EUR"))
                .andExpect(jsonPath("$.totalAmount").value(8.00));
    }

    @Test
    void unknownOrderIsReportedBeforeAnUnknownProduct() throws Exception {
        addItem(UUID.randomUUID(), itemRequest(UUID.randomUUID(), 1))
                .andExpect(status().isNotFound())
                .andExpect(jsonPath("$.error").value("not_found"));
    }

    @ParameterizedTest
    @ValueSource(strings = {"CANCELLED", "SUBMITTED", "CONFIRMED"})
    void unmodifiableOrderIsReportedBeforeAnUnknownProduct(String state) throws Exception {
        UUID orderId = createOrder("USD");
        addItem(orderId, itemRequest(product("39.90"), 2)).andExpect(status().isOk());
        makeUnmodifiable(orderId, state);
        OrderSnapshot before = snapshot(orderId);

        addItem(orderId, itemRequest(UUID.randomUUID(), 1))
                .andExpect(status().isConflict())
                .andExpect(jsonPath("$.error").value("order_not_modifiable"));

        assertEquals(before, snapshot(orderId));
    }

    @ParameterizedTest
    @ValueSource(ints = {0, -1})
    void refusesANonPositiveQuantity(int quantity) throws Exception {
        UUID orderId = createOrder("USD");
        OrderSnapshot before = snapshot(orderId);

        addItem(orderId, itemRequest(product("39.90"), quantity))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.error").value("validation_error"));

        assertEquals(before, snapshot(orderId));
    }

    @Test
    void refusesAMissingProductId() throws Exception {
        UUID orderId = createOrder("USD");
        OrderSnapshot before = snapshot(orderId);

        addItem(orderId, "{\"quantity\":1}")
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.error").value("validation_error"));

        assertEquals(before, snapshot(orderId));
    }

    @Test
    void priceChangeAppliesOnlyToItemsAddedAfterwards() throws Exception {
        UUID orderId = createOrder("USD");
        UUID lamp = product("39.90");
        addItem(orderId, itemRequest(lamp, 1)).andExpect(status().isOk());

        jdbcTemplate.update("UPDATE products SET price = ? WHERE id = ?",
                new BigDecimal("45.00"), lamp);

        assertPrices(orderId, "39.90", "39.90");

        addItem(orderId, itemRequest(lamp, 1)).andExpect(status().isOk());

        assertPrices(orderId, "84.90", "39.90", "45.00");
        List<JsonNode> events = itemAddedPayloads(orderId);
        assertEquals(2, events.size());
        assertAmount("39.90", events.getFirst().get("unitPrice"));
        assertAmount("45.00", events.getLast().get("unitPrice"));
        assertAmount("84.90", events.getLast().get("totalAmount"));
    }

    private record OrderSnapshot(
            String status,
            Long version,
            Instant updatedAt,
            BigDecimal total,
            Set<UUID> itemIds,
            Set<UUID> outboxEventIds
    ) {
    }

    private OrderSnapshot snapshot(UUID orderId) {
        Order order = orderRepository.findWithItemsById(orderId).orElseThrow();
        return new OrderSnapshot(
                order.getStatus().name(),
                order.getVersion(),
                order.getUpdatedAt(),
                order.getTotalAmount(),
                order.getItems().stream().map(OrderItem::getId)
                        .collect(Collectors.toSet()),
                outboxEventRepository.findAll().stream().map(OutboxEvent::getId)
                        .collect(Collectors.toSet()));
    }

    private void makeUnmodifiable(UUID orderId, String state) {
        if (state.equals("CANCELLED")) {
            orderService.cancelOrder(orderId);
            return;
        }
        orderService.submitOrder(orderId);
        if (state.equals("CONFIRMED")) {
            orderService.markItemReserved(orderId, orderService.getOrder(orderId)
                    .getItems().getFirst().getId());
        }
    }

    private void assertPrices(UUID orderId, String total, String... unitPrices)
            throws Exception {
        JsonNode order = body(mockMvc.perform(get("/api/orders/{orderId}", orderId))
                .andExpect(status().isOk()));

        assertAmount(total, order.get("totalAmount"));
        assertEquals(
                List.of(unitPrices).stream().map(BigDecimal::new)
                        .map(BigDecimal::stripTrailingZeros).sorted().toList(),
                order.get("items").valueStream()
                        .map(item -> new BigDecimal(item.get("unitPrice").asText()))
                        .map(BigDecimal::stripTrailingZeros).sorted().toList());
    }

    private static void assertAmount(String expected, JsonNode actual) {
        assertEquals(new BigDecimal(expected).stripTrailingZeros(),
                new BigDecimal(actual.asText()).stripTrailingZeros());
    }

    private List<JsonNode> itemAddedPayloads(UUID orderId) {
        return outboxEventRepository.findAll().stream()
                .filter(event -> orderId.equals(event.getAggregateId()))
                .filter(event -> "ORDER_ITEM_ADDED".equals(event.getEventType()))
                .sorted(Comparator.comparing(OutboxEvent::getOccurredAt))
                .map(event -> objectMapper.readTree(event.getPayload()))
                .toList();
    }

    private UUID namedProduct(String name, String price, String currency) {
        UUID productId = product(price, currency);
        jdbcTemplate.update("UPDATE products SET name = ? WHERE id = ?",
                name, productId);
        return productId;
    }

    private UUID createOrder(String currency) throws Exception {
        JsonNode order = body(mockMvc.perform(post("/api/orders")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"customerId\":\"%s\",\"currency\":\"%s\"}"
                                .formatted(UUID.randomUUID(), currency)))
                .andExpect(status().isCreated()));
        return UUID.fromString(order.get("id").asText());
    }

    private ResultActions addItem(UUID orderId, String request) throws Exception {
        return mockMvc.perform(post("/api/orders/{orderId}/items", orderId)
                .contentType(MediaType.APPLICATION_JSON)
                .content(request));
    }

    private static String itemRequest(UUID productId, int quantity) {
        return "{\"productId\":\"%s\",\"quantity\":%d}".formatted(productId, quantity);
    }

    private JsonNode body(ResultActions result) throws Exception {
        return objectMapper.readTree(
                result.andReturn().getResponse().getContentAsString());
    }
}
