"""
Closes the checkout flow: Payment Service consumes `order.created`, charges,
and publishes `payment.completed` or `payment.failed`; this consumer reacts
to those and drives the order's state machine. It also cancels orders whose
stock could not be reserved (`stock.reservation_failed`). These events carry
the order id inside `payload`, since their top-level entity id is the
payment or the product.
"""
from __future__ import annotations

import logging
from abc import ABC, abstractmethod

from app.infrastructure.messaging.consumer_loop import ConsumerLoop

logger = logging.getLogger(__name__)

PAYMENT_COMPLETED_TOPIC = "payment.completed"
PAYMENT_FAILED_TOPIC = "payment.failed"
STOCK_RESERVATION_FAILED_TOPIC = "stock.reservation_failed"
TOPICS = [PAYMENT_COMPLETED_TOPIC, PAYMENT_FAILED_TOPIC, STOCK_RESERVATION_FAILED_TOPIC]


class PaymentEventConsumer(ABC):
    @abstractmethod
    def start(self) -> None: ...


class KafkaPaymentEventConsumer(PaymentEventConsumer):
    def __init__(
        self,
        order_service,
        bootstrap_servers: str | None = None,
        group_id: str = "order-service-payment-consumer",
    ):
        self._order_service = order_service
        self.loop = ConsumerLoop(TOPICS, group_id, self._handle_message, bootstrap_servers)

    def start(self) -> None:
        self.loop.install_signal_handlers()
        self.loop.run()

    def _handle_message(self, topic: str, event: dict) -> None:
        """Raises on failure so the loop retries. A conflicting concurrent
        update (for example a customer cancel) raises too; the retry re-reads
        the order and decides again."""
        order_id = event.get("payload", {}).get("order_id")
        if not order_id:
            logger.error("Received %s event with no order_id in payload: %s", topic, event)
            return
        if topic == PAYMENT_COMPLETED_TOPIC:
            self._order_service.handle_payment_confirmed(order_id)
        elif topic == PAYMENT_FAILED_TOPIC:
            self._order_service.handle_payment_failed(order_id)
        elif topic == STOCK_RESERVATION_FAILED_TOPIC:
            self._order_service.handle_stock_reservation_failed(order_id)
