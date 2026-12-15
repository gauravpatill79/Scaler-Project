-- ---------------------------------------------------------------------
-- order_cancellations: written when order.cancelled is consumed, before
-- the payment row is inspected. process_payment refuses to charge a
-- cancelled order and re-checks after charging, so a cancellation that
-- arrives before, during, or after the charge never leaves a customer
-- charged for a cancelled order.
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS order_cancellations (
    order_id      CHAR(36)  NOT NULL PRIMARY KEY,
    cancelled_at  DATETIME  NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE = InnoDB;
