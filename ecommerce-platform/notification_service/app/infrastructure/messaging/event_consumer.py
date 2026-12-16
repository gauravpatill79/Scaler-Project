"""
Subscribes to every topic that has a notification rule. Because
notification is a pure reaction to other services' events, this is the only
way work enters the service besides the retry endpoint.

Events are read in the shape the publishing services produce: an entity id
at the top level (user_id, order_id, or payment_id), the event-specific
fields inside `payload`, and an `occurred_at` timestamp.
"""
from __future__ import annotations

from abc import ABC, abstractmethod

from app.infrastructure.messaging.consumer_loop import ConsumerLoop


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
        self.loop = ConsumerLoop(list(notification_service.topics), group_id, self._handle_message, bootstrap_servers)

    def start(self) -> None:
        self.loop.install_signal_handlers()
        self.loop.run()

    def _handle_message(self, topic: str, event: dict) -> None:
        self._service.handle_event(topic, event)
