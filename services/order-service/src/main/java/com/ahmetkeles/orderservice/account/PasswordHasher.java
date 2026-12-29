package com.ahmetkeles.orderservice.account;

import org.springframework.security.crypto.argon2.Argon2PasswordEncoder;
import org.springframework.stereotype.Component;

import java.util.Optional;
import java.util.UUID;

@Component
class PasswordHasher {

    private static final int MIN_LENGTH = 15;
    private static final int MAX_LENGTH = 128;

    private static final int SALT_BYTES = 16;
    private static final int HASH_BYTES = 32;
    private static final int LANES = 1;
    private static final int MEMORY_KIB = 19456;
    private static final int ITERATIONS = 2;

    private final Argon2PasswordEncoder encoder =
            new Argon2PasswordEncoder(SALT_BYTES, HASH_BYTES, LANES, MEMORY_KIB, ITERATIONS);

    private final String hashForUnknownEmails = encoder.encode(UUID.randomUUID().toString());

    boolean isAllowed(String password) {
        return length(password) >= MIN_LENGTH && canBeHashed(password);
    }

    String hash(String password) {
        return encoder.encode(password);
    }

    boolean matches(String password, Optional<String> storedHash) {
        if (!canBeHashed(password)) {
            return false;
        }

        boolean matches = encoder.matches(password, storedHash.orElse(hashForUnknownEmails));
        return matches && storedHash.isPresent();
    }

    private static boolean canBeHashed(String password) {
        return length(password) <= MAX_LENGTH
                && password.codePoints().noneMatch(PasswordHasher::isHalfACharacter);
    }

    private static int length(String password) {
        return password.codePointCount(0, password.length());
    }

    private static boolean isHalfACharacter(int codePoint) {
        return codePoint >= Character.MIN_SURROGATE && codePoint <= Character.MAX_SURROGATE;
    }
}
