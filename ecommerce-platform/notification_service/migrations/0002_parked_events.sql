-- Events whose recipient could not be resolved yet (for example an order
-- event consumed before the order.created that names its user). They are
-- processed when the awaited contact is recorded, and dropped after the
-- retention window. dedup_key keeps a redelivered event from parking twice.
CREATE TABLE IF NOT EXISTS parked_events (
    id           CHAR(36)     NOT NULL PRIMARY KEY,
    topic        VARCHAR(60)  NOT NULL,
    event_json   TEXT         NOT NULL,
    waiting_for  VARCHAR(80)  NOT NULL,
    dedup_key    VARCHAR(255) NOT NULL,
    parked_at    DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,

    UNIQUE KEY uq_parked_dedup (dedup_key),
    INDEX idx_parked_waiting (waiting_for),
    INDEX idx_parked_at (parked_at)
) ENGINE = InnoDB;
