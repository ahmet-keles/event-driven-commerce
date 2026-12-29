package com.ahmetkeles.orderservice.account;

import org.springframework.stereotype.Component;

import java.util.concurrent.Semaphore;
import java.util.function.Supplier;

@Component
class HashingLimit {

    private static final int RUNNING = 4;
    private static final int RUNNING_AND_WAITING = 50;

    private final Semaphore running = new Semaphore(RUNNING, true);
    private final Semaphore places = new Semaphore(RUNNING_AND_WAITING);

    <T> T run(Supplier<T> work) {
        if (!places.tryAcquire()) {
            throw new TooBusyException();
        }

        try {
            running.acquireUninterruptibly();
            try {
                return work.get();
            } finally {
                running.release();
            }
        } finally {
            places.release();
        }
    }
}
