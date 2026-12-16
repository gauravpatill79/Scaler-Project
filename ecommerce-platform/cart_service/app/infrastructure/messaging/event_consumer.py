"""Keeps carts consistent with the catalog: price changes update the line
price, and discontinuation or low stock flag the line as unavailable, so the
cart review (PRD 3.2) does not show stale information until checkout."""
from __future__ import annotations

import logging
from decimal import Decimal

from app.infrastructure.messaging.consumer_loop import ConsumerLoop

logger = logging.getLogger(__name__)

PRICE_CHANGED_TOPIC = "product.price_changed"
DISCONTINUED_TOPIC = "product.discontinued"
STOCK_CHANGED_TOPIC = "product.stock_changed"
TOPICS = [PRICE_CHANGED_TOPIC, DISCONTINUED_TOPIC, STOCK_CHANGED_TOPIC]


class KafkaProductEventConsumer:
    def __init__(self, cart_service, bootstrap_servers: str | None = None,
                 group_id: str = "cart-service-product-consumer"):
        self._service = cart_service
        self.loop = ConsumerLoop(TOPICS, group_id, self._handle_message, bootstrap_servers)

    def start(self) -> None:
        self.loop.install_signal_handlers()
        self.loop.run()

    def _handle_message(self, topic: str, event: dict) -> None:
        product_id = event.get("product_id")
        if not product_id:
            logger.error("Received %s event with no product_id: %s", topic, event)
            return
        payload = event.get("payload", {})
        if topic == PRICE_CHANGED_TOPIC:
            self._service.apply_price_change(product_id, Decimal(payload["new_price"]))
        elif topic == DISCONTINUED_TOPIC:
            self._service.mark_discontinued(product_id)
        elif topic == STOCK_CHANGED_TOPIC:
            self._service.apply_stock_level(product_id, int(payload["new_quantity"]))
