"""
The second Kafka consumer in the system, mirroring the pattern Order
Management Service established with its own payment-event consumer.
Listens for `order.created` (begins payment processing, per the HLD's
checkout flow) and `order.cancelled` (triggers a refund if the order had
already been paid).

Order Management Service publishes these events with `order_id` as the
top-level key and event-specific fields inside `payload` — this consumer
reads that exact shape, since it is the contract Order Service's own
README already documents for this service to honor.
"""
from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from decimal import Decimal

from app.domain.exceptions import DomainError
from app.infrastructure.messaging.consumer_loop import ConsumerLoop

logger = logging.getLogger(__name__)

ORDER_CREATED_TOPIC = "order.created"
ORDER_CANCELLED_TOPIC = "order.cancelled"


class OrderEventConsumer(ABC):
    @abstractmethod
    def start(self) -> None: ...


class KafkaOrderEventConsumer(OrderEventConsumer):
    def __init__(
        self,
        payment_service,
        bootstrap_servers: str | None = None,
        group_id: str = "payment-service-order-consumer",
    ):
        self._payment_service = payment_service
        self.loop = ConsumerLoop([ORDER_CREATED_TOPIC, ORDER_CANCELLED_TOPIC], group_id, self._handle_message,
                                 bootstrap_servers)

    def start(self) -> None:
        self.loop.install_signal_handlers()
        self.loop.run()

    def _handle_message(self, topic: str, event: dict) -> None:
        """Both handlers are idempotent per order, so the loop's retries
        cannot charge or refund twice. Domain errors are final outcomes (for
        example, refusing to charge a cancelled order), not failures."""
        order_id = event.get("order_id")
        if not order_id:
            logger.error("Received %s event with no order_id: %s", topic, event)
            return
        try:
            if topic == ORDER_CREATED_TOPIC:
                payload = event.get("payload", {})
                self._payment_service.process_payment(
                    order_id=order_id,
                    user_id=payload["user_id"],
                    amount=Decimal(payload["total_amount"]),
                    currency=payload.get("currency", "INR"),
                    method=payload["payment_method"],
                )
            elif topic == ORDER_CANCELLED_TOPIC:
                self._payment_service.handle_order_cancelled(order_id)
        except DomainError as exc:
            logger.info("Not processing %s for order %s: %s", topic, order_id, exc)
