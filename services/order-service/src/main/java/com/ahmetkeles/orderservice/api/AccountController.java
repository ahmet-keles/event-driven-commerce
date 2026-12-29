package com.ahmetkeles.orderservice.api;

import com.ahmetkeles.orderservice.account.AccountService;
import com.ahmetkeles.orderservice.account.LoggedInAccount;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import org.springframework.http.HttpStatus;
import org.springframework.http.converter.HttpMessageNotReadableException;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api")
public class AccountController {

    private final AccountService accountService;

    public AccountController(AccountService accountService) {
        this.accountService = accountService;
    }

    @PostMapping("/accounts")
    @ResponseStatus(HttpStatus.CREATED)
    public AccountResponse signUp(@Valid @RequestBody Credentials credentials) {
        accountService.signUp(credentials.email(), credentials.password());
        return new AccountResponse(credentials.email());
    }

    @PostMapping("/session")
    public AccountResponse logIn(@Valid @RequestBody Credentials credentials, HttpServletRequest request) {
        LoginSession.start(request, accountService.logIn(credentials.email(), credentials.password()));
        return new AccountResponse(credentials.email());
    }

    @GetMapping("/session")
    public AccountResponse whoIsLoggedIn() {
        return new AccountResponse(LoggedInAccount.id().flatMap(accountService::findEmail).orElse(null));
    }

    @DeleteMapping("/session")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public void logOut(HttpServletRequest request) {
        LoginSession.end(request);
    }

    // WHY: Spring logs unreadable JSON together with a piece of it, and here that can be the password.
    @ExceptionHandler(HttpMessageNotReadableException.class)
    @ResponseStatus(HttpStatus.BAD_REQUEST)
    public ApiError handleUnreadableBody() {
        return new ApiError(HttpStatus.BAD_REQUEST.value(), "validation_error", "The request is not valid JSON");
    }
}
