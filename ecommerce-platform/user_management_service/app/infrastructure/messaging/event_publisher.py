"""
Observer / Publish-Subscribe pattern: this service never talks to Notification
Service, Order Service, etc. directly. It publishes a fact ("user registered")
to Kafka and any number of downstream consumers react independently. This
keeps User Management Service decoupled from every future subscriber.
"""
from __future__ import annotations

import json
import logging
import os
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone

from app.domain.enums import UserEventType

logger = logging.getLogger(__name__)


@dataclass
class UserEvent:
    event_type: UserEventType
    user_id: str
    payload: dict
    occurred_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_json(self) -> str:
        body = asdict(self)
        body["event_type"] = self.event_type.value
        body["occurred_at"] = self.occurred_at.isoformat()
        return json.dumps(body)


class EventPublisher(ABC):
    @abstractmethod
    def publish(self, topic: str, event: UserEvent) -> None: ...


class KafkaEventPublisher(EventPublisher):
    """confluent-kafka producer. Construction does not contact the broker, so
    an unreachable broker fails only `publish`, which callers run after their
    database commit and treat as best-effort. `publish` waits for the broker
    acknowledgement (bounded by `timeout_seconds`) and raises if the event was
    not delivered, so callers can log the loss with the entity id."""

    def __init__(self, bootstrap_servers: str | None = None, timeout_seconds: float = 5.0):
        from confluent_kafka import Producer

        self._timeout = timeout_seconds
        self._producer = Producer(
            {
                "bootstrap.servers": bootstrap_servers or os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092"),
                "enable.idempotence": True,
                "acks": "all",
                "message.timeout.ms": int(timeout_seconds * 1000),
            }
        )

    def publish(self, topic: str, event: UserEvent) -> None:
        errors: list = []

        def _on_delivery(err, _msg) -> None:
            if err is not None:
                errors.append(err)

        # Keyed by the entity id so all events for one entity land on the same
        # partition, preserving per-entity ordering for consumers.
        self._producer.produce(topic, key=event.user_id, value=event.to_json(), on_delivery=_on_delivery)
        undelivered = self._producer.flush(self._timeout)
        if undelivered or errors:
            raise RuntimeError(f"Event {topic} for {event.user_id} was not delivered: {errors or 'timeout'}")


def publish_safely(publisher: EventPublisher, topic: str, event: UserEvent) -> None:
    """Publishes after the database commit. The request has already
    succeeded, so a broker failure is logged with the user id for replay
    instead of turning a committed change into an error response."""
    try:
        publisher.publish(topic, event)
    except Exception:
        logger.exception("Failed to publish %s for user %s after commit", topic, event.user_id)


class InMemoryEventPublisher(EventPublisher):
    """Test double — captures events instead of hitting a real broker."""

    def __init__(self):
        self.published: list[tuple[str, UserEvent]] = []

    def publish(self, topic: str, event: UserEvent) -> None:
        self.published.append((topic, event))
