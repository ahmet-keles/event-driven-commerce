package com.ahmetkeles.orderservice.api;

import com.ahmetkeles.orderservice.account.LoggedInAccount;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.web.servlet.HandlerInterceptor;

import java.time.Clock;
import java.time.Duration;

class LoggedInAccountInterceptor implements HandlerInterceptor {

    private final Clock clock;
    private final Duration sessionMaxAge;

    LoggedInAccountInterceptor(Clock clock, Duration sessionMaxAge) {
        this.clock = clock;
        this.sessionMaxAge = sessionMaxAge;
    }

    @Override
    public boolean preHandle(HttpServletRequest request, HttpServletResponse response, Object handler) {
        LoginSession.accountId(request, clock.instant(), sessionMaxAge).ifPresent(LoggedInAccount::set);
        return true;
    }
}
