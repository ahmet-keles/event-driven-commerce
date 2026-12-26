CREATE TABLE products (
    id UUID NOT NULL,
    name TEXT NOT NULL,
    price NUMERIC(38,2) NOT NULL,
    currency VARCHAR(3) NOT NULL,

    CONSTRAINT products_pkey PRIMARY KEY (id),
    CONSTRAINT products_price_nonnegative
        CHECK (price >= 0),
    CONSTRAINT products_currency_code_format
        CHECK (currency ~ '^[A-Z]{3}$')
);
