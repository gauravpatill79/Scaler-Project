-- A client-supplied key per checkout attempt. Unique per user, so a double
-- submit or a retried request returns the order already placed instead of
-- creating a second one. NULL keys are not constrained.
ALTER TABLE orders
    ADD COLUMN idempotency_key VARCHAR(100) NULL AFTER tracking_number,
    ADD UNIQUE KEY uq_order_idempotency (user_id, idempotency_key);
