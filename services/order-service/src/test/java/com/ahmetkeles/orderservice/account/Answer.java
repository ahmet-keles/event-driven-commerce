package com.ahmetkeles.orderservice.account;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

import java.net.http.HttpResponse;
import java.util.List;

record Answer(int status, String body, List<String> cookies) {

    private static final JsonMapper JSON = JsonMapper.builder().build();

    static Answer from(HttpResponse<String> response) {
        return new Answer(
                response.statusCode(),
                response.body(),
                response.headers().allValues("Set-Cookie"));
    }

    JsonNode json() {
        return JSON.readTree(body);
    }

    String text(String field) {
        JsonNode value = json().path(field);
        return value.isString() ? value.stringValue() : null;
    }
}
