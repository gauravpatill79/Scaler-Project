"""The Kafka consume loop used by this service's worker process.

- Offsets are committed only after a message has been handled or
  dead-lettered, never on a timer, so a crash redelivers instead of losing.
  Handlers are idempotent per entity, so redelivery is harmless.
- A message that keeps failing is retried `max_attempts` times and then
  published, unchanged, to the dead-letter topic with headers naming its
  origin and the error. One poison message therefore neither blocks its
  partition nor disappears with only a log line; it can be inspected and
  replayed from `dlq.<consumer group>`. If the dead-letter publish itself
  fails, the offset is not committed and the worker exits so it is retried
  after restart.
- SIGTERM and SIGINT stop the loop between messages; closing the consumer
  commits and leaves the group so partitions are reassigned immediately.
"""
from __future__ import annotations

import json
import logging
import os
import pathlib
import signal
import threading
from typing import Callable

logger = logging.getLogger(__name__)

Handler = Callable[[str, dict], None]
DeadLetterPublisher = Callable[[str, bytes | None, bytes, list[tuple[str, bytes]]], None]


def dead_letter_topic(group_id: str) -> str:
    return f"dlq.{group_id}"


class KafkaDeadLetterPublisher:
    def __init__(self, bootstrap_servers: str):
        from confluent_kafka import Producer

        self._producer = Producer({"bootstrap.servers": bootstrap_servers, "enable.idempotence": True, "acks": "all"})

    def __call__(self, topic: str, key: bytes | None, value: bytes, headers: list[tuple[str, bytes]]) -> None:
        errors: list = []
        self._producer.produce(topic, key=key, value=value, headers=headers,
                               on_delivery=lambda err, _msg: errors.append(err) if err else None)
        if self._producer.flush(10) or errors:
            raise RuntimeError(f"Could not dead-letter message to {topic}: {errors or 'timeout'}")


class ConsumerLoop:
    def __init__(
        self,
        topics: list[str],
        group_id: str,
        handler: Handler,
        bootstrap_servers: str | None = None,
        max_attempts: int = 3,
        backoff_seconds: float = 0.5,
        dead_letter: DeadLetterPublisher | None = None,
        stop_event: threading.Event | None = None,
    ):
        self.topics = topics
        self.group_id = group_id
        self._handler = handler
        self._bootstrap = bootstrap_servers or os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
        self._max_attempts = max_attempts
        self._backoff = backoff_seconds
        self._dead_letter = dead_letter
        self.stop_event = stop_event or threading.Event()

    def process(self, topic: str, key: bytes | None, raw: bytes, partition: int = -1, offset: int = -1) -> str:
        """Handles one message; returns "handled" or "dead_lettered"."""
        try:
            event = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            self._send_to_dead_letter(topic, key, raw, partition, offset, exc, attempts=0)
            return "dead_lettered"

        last_error: Exception | None = None
        for attempt in range(1, self._max_attempts + 1):
            try:
                self._handler(topic, event)
                return "handled"
            except Exception as exc:
                last_error = exc
                logger.exception("Attempt %d/%d failed for %s at %d:%d", attempt, self._max_attempts, topic,
                                 partition, offset)
                if attempt < self._max_attempts and not self.stop_event.wait(self._backoff * attempt):
                    continue
                if self.stop_event.is_set():
                    # Shutting down: leave the offset uncommitted so the
                    # message is retried after restart instead of dead-lettered.
                    raise
        self._send_to_dead_letter(topic, key, raw, partition, offset, last_error, attempts=self._max_attempts)
        return "dead_lettered"

    def _send_to_dead_letter(self, topic, key, raw, partition, offset, error, attempts) -> None:
        if self._dead_letter is None:
            self._dead_letter = KafkaDeadLetterPublisher(self._bootstrap)
        headers = [
            ("dlq.original_topic", topic.encode()),
            ("dlq.partition", str(partition).encode()),
            ("dlq.offset", str(offset).encode()),
            ("dlq.consumer_group", self.group_id.encode()),
            ("dlq.attempts", str(attempts).encode()),
            ("dlq.error", f"{type(error).__name__}: {error}"[:1000].encode()),
        ]
        self._dead_letter(dead_letter_topic(self.group_id), key, raw, headers)
        logger.error("Dead-lettered %s at %d:%d after %d attempts: %s", topic, partition, offset, attempts, error)

    def install_signal_handlers(self) -> None:
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda *_: self.stop_event.set())

    def run(self) -> None:
        from confluent_kafka import Consumer

        consumer = Consumer(
            {
                "bootstrap.servers": self._bootstrap,
                "group.id": self.group_id,
                "auto.offset.reset": "earliest",
                "enable.auto.commit": False,
            }
        )
        consumer.subscribe(self.topics)
        logger.info("Consumer %s started on %s", self.group_id, ", ".join(self.topics))
        # The worker has no HTTP port; touching this file on every poll lets
        # the container healthcheck detect a stalled or dead consume loop.
        heartbeat = os.getenv("CONSUMER_HEARTBEAT_FILE")
        try:
            while not self.stop_event.is_set():
                if heartbeat:
                    pathlib.Path(heartbeat).touch()
                message = consumer.poll(1.0)
                if message is None:
                    continue
                if message.error():
                    logger.error("Kafka consumer error: %s", message.error())
                    continue
                self.process(message.topic(), message.key(), message.value(), message.partition(), message.offset())
                consumer.commit(message=message, asynchronous=False)
        finally:
            consumer.close()
            logger.info("Consumer %s stopped", self.group_id)


class PeriodicJob(threading.Thread):
    """Runs `fn` every `interval_seconds` in the worker process until the
    shared stop event is set. Jobs are idempotent (conditional updates), so
    running more than one worker replica is safe."""

    def __init__(self, name: str, interval_seconds: float, fn: Callable[[], object], stop_event: threading.Event):
        super().__init__(name=name, daemon=True)
        self._interval = interval_seconds
        self._fn = fn
        self._stop_event = stop_event

    def run(self) -> None:
        while not self._stop_event.wait(self._interval):
            try:
                result = self._fn()
                if result:
                    logger.info("Job %s: %s", self.name, result)
            except Exception:
                logger.exception("Job %s failed; will run again in %ss", self.name, self._interval)
