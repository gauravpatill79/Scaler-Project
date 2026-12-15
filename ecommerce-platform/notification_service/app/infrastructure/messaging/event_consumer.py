"""
Subscribes to every topic that has a notification rule. Because
notification is a pure reaction to other services' events, this is the only
way work enters the service besides the retry endpoint.

Events are read in the shape the publishing services produce: an entity id
at the top level (user_id, order_id, or payment_id), the event-specific
fields inside `payload`, and an `occurred_at` timestamp.
"""
from __future__ import annotations

import json
import logging
import os
import pathlib
from abc import ABC, abstractmethod

logger = logging.getLogger(__name__)


class NotificationEventConsumer(ABC):
    @abstractmethod
    def start(self) -> None: ...


class KafkaNotificationEventConsumer(NotificationEventConsumer):
    def __init__(
        self,
        notification_service,
        bootstrap_servers: str | None = None,
        group_id: str = "notification-service-consumer",
    ):
        self._service = notification_service
        self._bootstrap_servers = bootstrap_servers or os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
        self._group_id = group_id

    def start(self) -> None:
        from confluent_kafka import Consumer

        topics = self._service.topics
        consumer = Consumer(
            {
                "bootstrap.servers": self._bootstrap_servers,
                "group.id": self._group_id,
                "auto.offset.reset": "earliest",
                "enable.auto.commit": True,
            }
        )
        consumer.subscribe(topics)
        logger.info("Notification consumer started, listening on %s", ", ".join(topics))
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
        try:
            self._service.handle_event(topic, event)
        except Exception:
            logger.exception("Failed to process %s event: %s", topic, event)
