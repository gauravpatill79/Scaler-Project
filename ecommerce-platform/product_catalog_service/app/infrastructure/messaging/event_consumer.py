"""Consumes order events to reserve and release stock. Handling is
idempotent per order (see StockReservationService), so the redelivery that
committing after handling can cause is harmless."""
from __future__ import annotations

import logging

from app.infrastructure.messaging.consumer_loop import ConsumerLoop

logger = logging.getLogger(__name__)

ORDER_CREATED_TOPIC = "order.created"
ORDER_CANCELLED_TOPIC = "order.cancelled"
ORDER_PAYMENT_FAILED_TOPIC = "order.payment_failed"
TOPICS = [ORDER_CREATED_TOPIC, ORDER_CANCELLED_TOPIC, ORDER_PAYMENT_FAILED_TOPIC]


class KafkaStockEventConsumer:
    def __init__(self, reservation_service, bootstrap_servers: str | None = None,
                 group_id: str = "product-catalog-stock-consumer"):
        self._service = reservation_service
        self.loop = ConsumerLoop(TOPICS, group_id, self._handle_message, bootstrap_servers)

    def start(self) -> None:
        self.loop.install_signal_handlers()
        self.loop.run()

    def _handle_message(self, topic: str, event: dict) -> None:
        order_id = event.get("order_id")
        if not order_id:
            logger.error("Received %s event with no order_id: %s", topic, event)
            return
        if topic == ORDER_CREATED_TOPIC:
            self._service.handle_order_created(event)
        elif topic in (ORDER_CANCELLED_TOPIC, ORDER_PAYMENT_FAILED_TOPIC):
            self._service.handle_order_released(order_id)
