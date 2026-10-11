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
        from kafka import KafkaConsumer

        topics = self._service.topics
        consumer = KafkaConsumer(
            *topics,
            bootstrap_servers=self._bootstrap_servers,
            group_id=self._group_id,
            value_deserializer=lambda v: json.loads(v.decode("utf-8")),
            auto_offset_reset="earliest",
            enable_auto_commit=True,
        )
        logger.info("Notification consumer started, listening on %s", ", ".join(topics))

        for message in consumer:
            self._handle_message(message.topic, message.value)

    def _handle_message(self, topic: str, event: dict) -> None:
        try:
            self._service.handle_event(topic, event)
        except Exception:
            logger.exception("Failed to process %s event: %s", topic, event)
