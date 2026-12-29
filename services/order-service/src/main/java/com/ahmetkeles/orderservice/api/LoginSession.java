package com.ahmetkeles.orderservice.api;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpSession;
import org.springframework.session.FindByIndexNameSessionRepository;

import java.time.Duration;
import java.time.Instant;
import java.util.Optional;
import java.util.UUID;

final class LoginSession {

    private static final String ACCOUNT_ID = FindByIndexNameSessionRepository.PRINCIPAL_NAME_INDEX_NAME;

    private LoginSession() {
    }

    static void start(HttpServletRequest request, UUID accountId) {
        end(request);
        request.getSession(true).setAttribute(ACCOUNT_ID, accountId.toString());
    }

    static void end(HttpServletRequest request) {
        HttpSession session = request.getSession(false);
        if (session != null) {
            session.invalidate();
        }
    }

    static Optional<UUID> accountId(HttpServletRequest request, Instant now, Duration maxAge) {
        HttpSession session = request.getSession(false);
        if (session == null) {
            return Optional.empty();
        }

        if (!Instant.ofEpochMilli(session.getCreationTime()).plus(maxAge).isAfter(now)) {
            session.invalidate();
            return Optional.empty();
        }

        return Optional.ofNullable((String) session.getAttribute(ACCOUNT_ID)).map(UUID::fromString);
    }
}
