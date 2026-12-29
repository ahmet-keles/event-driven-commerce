package com.ahmetkeles.orderservice.api;

import com.ahmetkeles.orderservice.account.EmailTakenException;
import com.ahmetkeles.orderservice.account.InvalidPasswordException;
import com.ahmetkeles.orderservice.account.LoginFailedException;
import com.ahmetkeles.orderservice.account.NotLoggedInException;
import com.ahmetkeles.orderservice.account.TooBusyException;
import com.ahmetkeles.orderservice.account.TooManyAttemptsException;
import com.ahmetkeles.orderservice.domain.EmptyOrderSubmissionException;
import com.ahmetkeles.orderservice.domain.OrderNotModifiableException;
import com.ahmetkeles.orderservice.service.CurrencyMismatchException;
import com.ahmetkeles.orderservice.service.OrderNotFoundException;
import com.ahmetkeles.orderservice.service.ProductNotFoundException;
import org.springframework.dao.OptimisticLockingFailureException;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.MethodArgumentNotValidException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;
import org.springframework.web.method.annotation.MethodArgumentTypeMismatchException;

@RestControllerAdvice
public class RestExceptionHandler {

    @ExceptionHandler(OrderNotFoundException.class)
    public ResponseEntity<ApiError> handleOrderNotFound() {
        return error(HttpStatus.NOT_FOUND, "not_found", "Order not found");
    }

    @ExceptionHandler(ProductNotFoundException.class)
    public ResponseEntity<ApiError> handleProductNotFound() {
        return error(HttpStatus.NOT_FOUND, "product_not_found", "Product not found");
    }

    @ExceptionHandler(CurrencyMismatchException.class)
    public ResponseEntity<ApiError> handleCurrencyMismatch() {
        return error(
                HttpStatus.CONFLICT,
                "currency_mismatch",
                "Product currency differs from the order currency"
        );
    }

    @ExceptionHandler(OrderNotModifiableException.class)
    public ResponseEntity<ApiError> handleOrderNotModifiable() {
        return error(
                HttpStatus.CONFLICT,
                "order_not_modifiable",
                "Order can no longer be modified"
        );
    }

    @ExceptionHandler(EmptyOrderSubmissionException.class)
    public ResponseEntity<ApiError> handleEmptyOrderSubmission() {
        return error(
                HttpStatus.CONFLICT,
                "order_empty",
                "Order has no items to submit"
        );
    }

    @ExceptionHandler(OptimisticLockingFailureException.class)
    public ResponseEntity<ApiError> handleOptimisticLockingFailure() {
        return error(
                HttpStatus.CONFLICT,
                "concurrent_modification",
                "The order was modified concurrently; retry the request"
        );
    }

    @ExceptionHandler({MethodArgumentNotValidException.class, MethodArgumentTypeMismatchException.class})
    public ResponseEntity<ApiError> handleValidationFailure() {
        return error(HttpStatus.BAD_REQUEST, "validation_error", "Request validation failed");
    }

    @ExceptionHandler(IllegalArgumentException.class)
    public ResponseEntity<ApiError> handleIllegalArgument() {
        return error(HttpStatus.BAD_REQUEST, "invalid_argument", "Invalid request");
    }

    @ExceptionHandler(EmailTakenException.class)
    public ResponseEntity<ApiError> handleEmailTaken() {
        return error(HttpStatus.CONFLICT, "email_taken", "There is already an account with this email");
    }

    @ExceptionHandler(InvalidPasswordException.class)
    public ResponseEntity<ApiError> handleInvalidPassword() {
        return error(HttpStatus.BAD_REQUEST, "validation_error", "The password must have 15 to 128 characters");
    }

    @ExceptionHandler(LoginFailedException.class)
    public ResponseEntity<ApiError> handleLoginFailed() {
        return error(HttpStatus.UNAUTHORIZED, "login_failed", "Email or password is wrong");
    }

    @ExceptionHandler(TooManyAttemptsException.class)
    public ResponseEntity<ApiError> handleTooManyAttempts() {
        return error(
                HttpStatus.TOO_MANY_REQUESTS,
                "too_many_attempts",
                "Too many wrong tries. Wait 15 minutes and try again"
        );
    }

    @ExceptionHandler(TooBusyException.class)
    public ResponseEntity<ApiError> handleTooBusy() {
        return error(HttpStatus.SERVICE_UNAVAILABLE, "too_busy", "The shop is busy. Try again in a moment");
    }

    @ExceptionHandler(NotLoggedInException.class)
    public ResponseEntity<ApiError> handleNotLoggedIn() {
        return error(HttpStatus.UNAUTHORIZED, "not_logged_in", "Log in first");
    }

    @ExceptionHandler(OtherWebsiteException.class)
    public ResponseEntity<ApiError> handleOtherWebsite() {
        return error(HttpStatus.FORBIDDEN, "other_website", "This request did not come from the shop's own page");
    }

    private ResponseEntity<ApiError> error(HttpStatus status, String error, String message) {
        return ResponseEntity.status(status).body(new ApiError(status.value(), error, message));
    }
}
