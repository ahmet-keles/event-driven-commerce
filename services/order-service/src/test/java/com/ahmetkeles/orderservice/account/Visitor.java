package com.ahmetkeles.orderservice.account;

import tools.jackson.databind.json.JsonMapper;

import java.io.IOException;
import java.io.UncheckedIOException;
import java.net.HttpCookie;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpRequest.BodyPublishers;
import java.net.http.HttpResponse.BodyHandlers;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.UUID;
import java.util.stream.Collectors;

/**
 * Calls the API over HTTP like one browser: it keeps the cookies it gets, sends them back and
 * says which website the call comes from.
 */
final class Visitor {

    private static final HttpClient HTTP =
            HttpClient.newBuilder().version(HttpClient.Version.HTTP_1_1).build();
    private static final JsonMapper JSON = JsonMapper.builder().build();

    private final String shop;
    private final Map<String, String> website;
    private final Map<String, String> cookies = new LinkedHashMap<>();

    private Visitor(String shop, Map<String, String> website, Map<String, String> cookies) {
        this.shop = shop;
        this.website = website;
        this.cookies.putAll(cookies);
    }

    static Visitor onThePageOf(String shop) {
        return new Visitor(shop, Map.of("Origin", shop, "Sec-Fetch-Site", "same-origin"), Map.of());
    }

    Visitor sending(Map<String, String> otherWebsite) {
        return new Visitor(shop, otherWebsite, cookies);
    }

    Visitor withCookies(Map<String, String> otherCookies) {
        return new Visitor(shop, website, otherCookies);
    }

    Map<String, String> cookies() {
        return Map.copyOf(cookies);
    }

    Answer signUp(String email, String password) {
        return signUp(credentials(email, password));
    }

    Answer signUp(String body) {
        return send("POST", "/api/accounts", body);
    }

    Answer logIn(String email, String password) {
        return logIn(credentials(email, password));
    }

    Answer logIn(String body) {
        return send("POST", "/api/session", body);
    }

    Answer logOut() {
        return send("DELETE", "/api/session", "");
    }

    Answer session() {
        return send("GET", "/api/session", "");
    }

    Answer createOrder(UUID customerId) {
        return send("POST", "/api/orders",
                "{\"customerId\":\"%s\",\"currency\":\"USD\"}".formatted(customerId));
    }

    Answer addItem(UUID orderId, UUID productId) {
        return send("POST", "/api/orders/" + orderId + "/items",
                "{\"productId\":\"%s\",\"quantity\":1}".formatted(productId));
    }

    Answer submit(UUID orderId) {
        return send("POST", "/api/orders/" + orderId + "/submit", "");
    }

    Answer read(UUID orderId) {
        return send("GET", "/api/orders/" + orderId, "");
    }

    Answer orders() {
        return send("GET", "/api/orders", "");
    }

    private static String credentials(String email, String password) {
        return JSON.writeValueAsString(Map.of("email", email, "password", password));
    }

    private Answer send(String method, String path, String body) {
        HttpRequest.Builder request = HttpRequest.newBuilder(URI.create(shop + path))
                .method(method, body.isEmpty() ? BodyPublishers.noBody() : BodyPublishers.ofString(body));
        website.forEach(request::header);
        if (!body.isEmpty()) {
            request.header("Content-Type", "application/json");
        }
        if (!cookies.isEmpty()) {
            request.header("Cookie", cookies.entrySet().stream()
                    .map(cookie -> cookie.getKey() + "=" + cookie.getValue())
                    .collect(Collectors.joining("; ")));
        }
        try {
            Answer answer = Answer.from(HTTP.send(request.build(), BodyHandlers.ofString()));
            answer.cookies().forEach(this::keep);
            return answer;
        } catch (IOException exception) {
            throw new UncheckedIOException(exception);
        } catch (InterruptedException exception) {
            Thread.currentThread().interrupt();
            throw new IllegalStateException(exception);
        }
    }

    private void keep(String header) {
        HttpCookie cookie = HttpCookie.parse(header).getFirst();
        if (cookie.getValue().isEmpty() || cookie.getMaxAge() == 0) {
            cookies.remove(cookie.getName());
        } else {
            cookies.put(cookie.getName(), cookie.getValue());
        }
    }
}
