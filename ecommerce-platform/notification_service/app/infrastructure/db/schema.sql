-- =====================================================================
-- Notification Service — MySQL Schema
-- Database: notification_service_db
--
-- user_contacts and order_contacts are local projections built from
-- user.registered and order.created events. Later events (order.shipped,
-- payment.completed, ...) carry only an order id, so recipients are
-- resolved here instead of calling the other services synchronously.
-- =====================================================================

CREATE DATABASE IF NOT EXISTS notification_service_db
    CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;

USE notification_service_db;

CREATE TABLE IF NOT EXISTS user_contacts (
    user_id     CHAR(36)     NOT NULL PRIMARY KEY,
    email       VARCHAR(255) NOT NULL,
    updated_at  DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP
                             ON UPDATE CURRENT_TIMESTAMP
) ENGINE = InnoDB;

CREATE TABLE IF NOT EXISTS order_contacts (
    order_id    CHAR(36)     NOT NULL PRIMARY KEY,
    user_id     CHAR(36)     NOT NULL,
    created_at  DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,

    INDEX idx_order_contact_user (user_id)
) ENGINE = InnoDB;

-- ---------------------------------------------------------------------
-- notifications: delivery log and idempotency record. dedup_key is built
-- from topic + entity id + event timestamp, so a redelivered Kafka event
-- cannot send the same email twice. contains_secret marks messages whose
-- body holds a credential (password reset link); the body is replaced
-- with a placeholder once the message has been sent.
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS notifications (
    id               CHAR(36)     NOT NULL PRIMARY KEY,
    user_id          CHAR(36)     NOT NULL,
    channel          ENUM('EMAIL') NOT NULL DEFAULT 'EMAIL',
    recipient        VARCHAR(255) NOT NULL,
    event_type       VARCHAR(60)  NOT NULL,
    subject          VARCHAR(255) NOT NULL,
    body             TEXT         NOT NULL,
    status           ENUM('PENDING', 'SENT', 'FAILED') NOT NULL DEFAULT 'PENDING',
    attempts         SMALLINT UNSIGNED NOT NULL DEFAULT 0,
    failure_reason   VARCHAR(500) NULL,
    contains_secret  BOOLEAN      NOT NULL DEFAULT FALSE,
    dedup_key        VARCHAR(255) NOT NULL,
    created_at       DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    sent_at          DATETIME     NULL,

    UNIQUE KEY uq_notification_dedup (dedup_key),
    INDEX idx_notification_user (user_id, created_at),
    INDEX idx_notification_retry (status, attempts)
) ENGINE = InnoDB;
