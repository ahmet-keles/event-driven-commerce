package com.ahmetkeles.orderservice.api;

import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.boot.session.autoconfigure.DefaultCookieSerializerCustomizer;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.web.servlet.config.annotation.InterceptorRegistry;
import org.springframework.web.servlet.config.annotation.WebMvcConfigurer;

import java.time.Clock;

@Configuration
@EnableConfigurationProperties({WebsiteProperties.class, SessionAgeProperties.class})
class LoginWebConfig implements WebMvcConfigurer {

    private final WebsiteProperties website;
    private final SessionAgeProperties session;

    LoginWebConfig(WebsiteProperties website, SessionAgeProperties session) {
        this.website = website;
        this.session = session;
    }

    @Override
    public void addInterceptors(InterceptorRegistry registry) {
        registry.addInterceptor(new OtherWebsiteInterceptor(website.publicOrigin()));
        registry.addInterceptor(new LoggedInAccountInterceptor(Clock.systemUTC(), session.maxAge()));
    }

    @Bean
    static DefaultCookieSerializerCustomizer sessionCookie(SessionAgeProperties session) {
        return cookie -> {
            // WHY: a Base64 cookie can hide a zero byte, which PostgreSQL refuses with an error.
            cookie.setUseBase64Encoding(false);
            cookie.setCookieMaxAge(Math.toIntExact(session.maxAge().toSeconds()));
        };
    }
}
