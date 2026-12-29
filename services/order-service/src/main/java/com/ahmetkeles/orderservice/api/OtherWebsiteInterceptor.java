package com.ahmetkeles.orderservice.api;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.http.HttpHeaders;
import org.springframework.web.servlet.HandlerInterceptor;

import java.util.Set;

class OtherWebsiteInterceptor implements HandlerInterceptor {

    private static final Set<String> READ_ONLY = Set.of("GET", "HEAD", "OPTIONS", "TRACE");

    private final String publicOrigin;

    OtherWebsiteInterceptor(String publicOrigin) {
        this.publicOrigin = publicOrigin;
    }

    @Override
    public boolean preHandle(HttpServletRequest request, HttpServletResponse response, Object handler) {
        if (!READ_ONLY.contains(request.getMethod()) && !isFromTheShop(request)) {
            throw new OtherWebsiteException();
        }
        return true;
    }

    private boolean isFromTheShop(HttpServletRequest request) {
        String site = request.getHeader("Sec-Fetch-Site");
        String origin = request.getHeader(HttpHeaders.ORIGIN);

        if (site == null && origin == null) {
            return request.getRequestedSessionId() == null;
        }

        return (site == null || site.equals("same-origin"))
                && (origin == null || origin.equalsIgnoreCase(shopOrigin(request)));
    }

    private String shopOrigin(HttpServletRequest request) {
        return publicOrigin.isEmpty()
                ? request.getScheme() + "://" + request.getHeader(HttpHeaders.HOST)
                : publicOrigin;
    }
}
