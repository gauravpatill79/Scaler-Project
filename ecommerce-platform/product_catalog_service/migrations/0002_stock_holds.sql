-- ---------------------------------------------------------------------
-- stock_order_holds: one row per order that reached stock reservation.
-- The primary key serialises concurrent deliveries of the same order and
-- makes redelivery a no-op. FAILED and RELEASED are terminal, so a failed
-- or already-cancelled order is never reserved later.
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS stock_order_holds (
    order_id    CHAR(36)  NOT NULL PRIMARY KEY,
    status      ENUM('RESERVED', 'RELEASED', 'FAILED') NOT NULL,
    created_at  DATETIME  NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at  DATETIME  NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,

    INDEX idx_hold_status (status, created_at)
) ENGINE = InnoDB;

-- ---------------------------------------------------------------------
-- stock_order_hold_items: the quantities a RESERVED hold took, so a
-- release returns exactly what was reserved.
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS stock_order_hold_items (
    order_id    CHAR(36)      NOT NULL,
    product_id  CHAR(36)      NOT NULL,
    quantity    INT UNSIGNED  NOT NULL,

    PRIMARY KEY (order_id, product_id),
    CONSTRAINT fk_hold_item_hold FOREIGN KEY (order_id)
        REFERENCES stock_order_holds (order_id) ON DELETE CASCADE
) ENGINE = InnoDB;
