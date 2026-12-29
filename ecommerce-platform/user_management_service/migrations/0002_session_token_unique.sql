-- Refresh tokens are looked up by their SHA-256 hex digest, and the digest
-- must identify exactly one session: rotation and reuse detection both
-- depend on it.
ALTER TABLE user_sessions
    MODIFY refresh_token_hash CHAR(64) NOT NULL,
    ADD UNIQUE KEY uq_session_token (refresh_token_hash),
    ADD INDEX idx_session_expiry (expires_at);
