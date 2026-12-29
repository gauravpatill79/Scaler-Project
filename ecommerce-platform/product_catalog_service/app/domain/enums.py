from enum import Enum


class ProductStatus(str, Enum):
    DRAFT = "DRAFT"
    ACTIVE = "ACTIVE"
    OUT_OF_STOCK = "OUT_OF_STOCK"
    DISCONTINUED = "DISCONTINUED"


class ProductEventType(str, Enum):
    """Kafka event topics this service publishes. Order/Cart Services
    subscribe to these to react to price and availability changes."""
    PRODUCT_CREATED = "product.created"
    PRODUCT_UPDATED = "product.updated"
    PRODUCT_PRICE_CHANGED = "product.price_changed"
    PRODUCT_STOCK_CHANGED = "product.stock_changed"
    PRODUCT_DISCONTINUED = "product.discontinued"
    STOCK_RESERVATION_FAILED = "stock.reservation_failed"


class HoldStatus(str, Enum):
    """Per-order stock hold. RELEASED is also written as a tombstone when a
    cancellation arrives before the reservation, and FAILED is kept, so a
    late or redelivered order.created never reserves for that order."""
    RESERVED = "RESERVED"
    RELEASED = "RELEASED"
    FAILED = "FAILED"
