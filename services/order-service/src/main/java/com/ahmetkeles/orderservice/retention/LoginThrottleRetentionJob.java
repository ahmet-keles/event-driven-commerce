package com.ahmetkeles.orderservice.retention;

import com.ahmetkeles.orderservice.account.LoginThrottle;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

@Component
@ConditionalOnProperty(
        name = "app.retention.enabled",
        havingValue = "true",
        matchIfMissing = true
)
class LoginThrottleRetentionJob {

    private final LoginThrottle loginThrottle;

    LoginThrottleRetentionJob(LoginThrottle loginThrottle) {
        this.loginThrottle = loginThrottle;
    }

    @Scheduled(fixedDelayString = "${app.retention.interval-ms:300000}")
    void run() {
        loginThrottle.deleteStale();
    }
}
