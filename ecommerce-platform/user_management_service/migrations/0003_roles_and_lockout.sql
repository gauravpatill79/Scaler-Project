-- Roles for authorization, and a time-based lockout that replaces the
-- permanent suspension after repeated failed sign-ins.
ALTER TABLE users
    ADD COLUMN role ENUM('CUSTOMER', 'ADMIN') NOT NULL DEFAULT 'CUSTOMER' AFTER status,
    ADD COLUMN locked_until DATETIME NULL AFTER failed_login_attempts;

-- Accounts suspended by the old rule were suspended only for failed
-- sign-ins (nothing else suspends), so they are restored.
UPDATE users SET status = 'ACTIVE', failed_login_attempts = 0 WHERE status = 'SUSPENDED';
