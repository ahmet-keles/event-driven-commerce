ALTER TABLE orders
    DROP CONSTRAINT orders_payment_status_check,
    ADD CONSTRAINT orders_payment_status_check
        CHECK (payment_status IN
            ('NOT_STARTED', 'PENDING', 'COMPLETED', 'FAILED', 'NOT_REQUIRED'));
