package com.ahmetkeles.orderservice.api;

import jakarta.validation.constraints.Email;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;

import java.util.Locale;

public record Credentials(
        @NotBlank @Email @Size(max = 254) @Pattern(regexp = "\\p{Graph}*") String email,
        @NotNull String password
) {

    public Credentials {
        email = email == null ? null : email.strip().toLowerCase(Locale.ROOT);
    }

    @Override
    public String toString() {
        return "Credentials[hidden]";
    }
}
