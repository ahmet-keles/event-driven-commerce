package com.ahmetkeles.orderservice.account;

import com.ahmetkeles.orderservice.account.AccountRepository.StoredLogin;
import org.springframework.stereotype.Service;

import java.util.Optional;
import java.util.UUID;

@Service
public class AccountService {

    private final AccountRepository accountRepository;
    private final PasswordHasher passwordHasher;
    private final LoginThrottle loginThrottle;
    private final HashingLimit hashingLimit;

    AccountService(
            AccountRepository accountRepository,
            PasswordHasher passwordHasher,
            LoginThrottle loginThrottle,
            HashingLimit hashingLimit
    ) {
        this.accountRepository = accountRepository;
        this.passwordHasher = passwordHasher;
        this.loginThrottle = loginThrottle;
        this.hashingLimit = hashingLimit;
    }

    public void signUp(String email, String password) {
        if (!passwordHasher.isAllowed(password)) {
            throw new InvalidPasswordException();
        }

        String hash = hashingLimit.run(() -> passwordHasher.hash(password));

        if (!accountRepository.create(email, hash)) {
            throw new EmailTakenException();
        }
    }

    public UUID logIn(String email, String password) {
        return hashingLimit.run(() -> checkLogin(email, password));
    }

    public Optional<String> findEmail(UUID accountId) {
        return accountRepository.findEmail(accountId);
    }

    private UUID checkLogin(String email, String password) {
        if (!loginThrottle.allowTry(email)) {
            throw new TooManyAttemptsException();
        }

        Optional<StoredLogin> login = accountRepository.findLogin(email);

        if (!passwordHasher.matches(password, login.map(StoredLogin::passwordHash))) {
            throw new LoginFailedException();
        }

        loginThrottle.reset(email);
        return login.orElseThrow().accountId();
    }
}
