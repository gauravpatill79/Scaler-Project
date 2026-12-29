-- Supports the unpaid-order expiry job, which scans PENDING_PAYMENT orders
-- by age.
ALTER TABLE orders ADD INDEX idx_order_status_created (status, created_at);
