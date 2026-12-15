"""Consumes order events to reserve and release stock.

Offsets are committed only after a message has been handled (or given up
on), not on a timer: with auto-commit, a crash between the commit and the
reservation would lose the reservation and allow overselling. Handling is
idempotent per order, so the redelivery that manual commits can cause is
harmless."""
from __future__ import annotations

import json
import logging
import os
import pathlib
import time

logger = logging.getLogger(__name__)

ORDER_CREATED_TOPIC = "order.created"
ORDER_CANCELLED_TOPIC = "order.cancelled"
ORDER_PAYMENT_FAILED_TOPIC = "order.payment_failed"
MAX_ATTEMPTS = 3


class KafkaStockEventConsumer:
    def __init__(self, reservation_service, bootstrap_servers: str | None = None,
                 group_id: str = "product-catalog-stock-consumer"):
        self._service = reservation_service
        self._bootstrap_servers = bootstrap_servers or os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
        self._group_id = group_id

    def start(self) -> None:
        from confluent_kafka import Consumer

        consumer = Consumer(
            {
                "bootstrap.servers": self._bootstrap_servers,
                "group.id": self._group_id,
                "auto.offset.reset": "earliest",
                "enable.auto.commit": False,
            }
        )
        topics = [ORDER_CREATED_TOPIC, ORDER_CANCELLED_TOPIC, ORDER_PAYMENT_FAILED_TOPIC]
        consumer.subscribe(topics)
        logger.info("Stock consumer started, listening on %s", ", ".join(topics))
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
                self._handle_with_retries(message.topic(), message.value())
                consumer.commit(message=message, asynchronous=False)
        finally:
            consumer.close()

    def _handle_with_retries(self, topic: str, raw: bytes) -> None:
        try:
            event = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            logger.error("Dropping undecodable message on %s: %r", topic, raw[:200])
            return
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                self._handle_message(topic, event)
                return
            except Exception:
                logger.exception("Attempt %d/%d failed for %s event %s", attempt, MAX_ATTEMPTS, topic, event)
                time.sleep(0.5 * attempt)
        logger.error("Giving up on %s event after %d attempts: %s", topic, MAX_ATTEMPTS, event)

    def _handle_message(self, topic: str, event: dict) -> None:
        order_id = event.get("order_id")
        if not order_id:
            logger.error("Received %s event with no order_id: %s", topic, event)
            return
        if topic == ORDER_CREATED_TOPIC:
            self._service.handle_order_created(event)
        elif topic in (ORDER_CANCELLED_TOPIC, ORDER_PAYMENT_FAILED_TOPIC):
            self._service.handle_order_released(order_id)
