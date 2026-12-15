"""
Closes the checkout flow: Payment Service consumes `order.created`, charges,
and publishes `payment.completed` or `payment.failed`; this consumer reacts
to those and drives the order's state machine. It also cancels orders whose
stock could not be reserved (`stock.reservation_failed`). These events carry
the order id inside `payload`, since their top-level entity id is the
payment or the product.
"""
from __future__ import annotations

import json
import logging
import os
import pathlib
from abc import ABC, abstractmethod

logger = logging.getLogger(__name__)

PAYMENT_COMPLETED_TOPIC = "payment.completed"
PAYMENT_FAILED_TOPIC = "payment.failed"
STOCK_RESERVATION_FAILED_TOPIC = "stock.reservation_failed"
MAX_ATTEMPTS = 3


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
        self._bootstrap_servers = bootstrap_servers or os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
        self._group_id = group_id

    def start(self) -> None:
        from confluent_kafka import Consumer

        consumer = Consumer(
            {
                "bootstrap.servers": self._bootstrap_servers,
                "group.id": self._group_id,
                "auto.offset.reset": "earliest",
                "enable.auto.commit": True,
            }
        )
        consumer.subscribe([PAYMENT_COMPLETED_TOPIC, PAYMENT_FAILED_TOPIC, STOCK_RESERVATION_FAILED_TOPIC])
        logger.info("Order event consumer started, listening on payment and stock events")
        # The worker has no HTTP port; touching this file on every poll lets
        # the container healthcheck detect a stalled or dead consume loop.
        heartbeat = os.getenv("CONSUMER_HEARTBEAT_FILE")
        try:
            while True:
                if heartbeat:
                    pathlib.Path(heartbeat).touch()
                message = consumer.poll(1.0)
                if message is None:
                    continue
                if message.error():
                    logger.error("Kafka consumer error: %s", message.error())
                    continue
                self._handle_message(message.topic(), json.loads(message.value().decode("utf-8")))
        finally:
            consumer.close()

    def _handle_message(self, topic: str, event: dict) -> None:
        order_id = event.get("payload", {}).get("order_id")
        if not order_id:
            logger.error("Received %s event with no order_id in payload: %s", topic, event)
            return

        # A conflicting concurrent update (for example a customer cancel)
        # raises; the retry re-reads the order and decides again.
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                if topic == PAYMENT_COMPLETED_TOPIC:
                    self._order_service.handle_payment_confirmed(order_id)
                elif topic == PAYMENT_FAILED_TOPIC:
                    self._order_service.handle_payment_failed(order_id)
                elif topic == STOCK_RESERVATION_FAILED_TOPIC:
                    self._order_service.handle_stock_reservation_failed(order_id)
                return
            except Exception:
                logger.exception("Attempt %d/%d failed for %s event, order %s", attempt, MAX_ATTEMPTS, topic, order_id)
        logger.error("Giving up on %s event for order %s after %d attempts", topic, order_id, MAX_ATTEMPTS)
