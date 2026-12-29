package com.ahmetkeles.orderservice.account;

import org.springframework.web.context.request.RequestAttributes;
import org.springframework.web.context.request.RequestContextHolder;

import java.util.Optional;
import java.util.UUID;

public final class LoggedInAccount {

    private static final String ATTRIBUTE = LoggedInAccount.class.getName();

    private LoggedInAccount() {
    }

    public static Optional<UUID> id() {
        return Optional.ofNullable(RequestContextHolder.getRequestAttributes())
                .map(request -> (UUID) request.getAttribute(ATTRIBUTE, RequestAttributes.SCOPE_REQUEST));
    }

    public static void set(UUID accountId) {
        RequestContextHolder.currentRequestAttributes()
                .setAttribute(ATTRIBUTE, accountId, RequestAttributes.SCOPE_REQUEST);
    }
}
