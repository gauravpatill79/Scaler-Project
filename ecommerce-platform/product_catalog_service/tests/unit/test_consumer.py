"""The consume loop retries a failing message, dead-letters it after the
last attempt with its origin in headers, and routes order events."""
from __future__ import annotations

import json

from app.infrastructure.messaging.event_consumer import KafkaStockEventConsumer


class Recorder:
    def __init__(self, failures: int = 0):
        self.calls = []
        self.failures = failures

    def handle_order_created(self, event):
        self.calls.append(("created", event["order_id"]))
        if self.failures:
            self.failures -= 1
            raise RuntimeError("database unavailable")

    def handle_order_released(self, order_id):
        self.calls.append(("released", order_id))


class DeadLetters:
    def __init__(self):
        self.sent = []

    def __call__(self, topic, key, value, headers):
        self.sent.append((topic, key, value, dict(headers)))


def _raw(order_id):
    return json.dumps({"event_type": "x", "order_id": order_id, "payload": {"items": []}}).encode()


def _consumer(rec, dlq):
    consumer = KafkaStockEventConsumer(rec)
    consumer.loop._backoff = 0
    consumer.loop._dead_letter = dlq
    return consumer


def test_routes_created_cancelled_and_payment_failed():
    rec, dlq = Recorder(), DeadLetters()
    loop = _consumer(rec, dlq).loop
    for topic, oid in [("order.created", "o1"), ("order.cancelled", "o2"), ("order.payment_failed", "o3")]:
        assert loop.process(topic, oid.encode(), _raw(oid)) == "handled"
    assert rec.calls == [("created", "o1"), ("released", "o2"), ("released", "o3")]
    assert dlq.sent == []


def test_dead_letters_after_three_attempts_with_origin():
    rec, dlq = Recorder(failures=5), DeadLetters()
    outcome = _consumer(rec, dlq).loop.process("order.created", b"o1", _raw("o1"), partition=2, offset=41)

    assert outcome == "dead_lettered"
    assert len(rec.calls) == 3
    topic, key, value, headers = dlq.sent[0]
    assert topic == "dlq.product-catalog-stock-consumer"
    assert (key, value) == (b"o1", _raw("o1"))
    assert headers["dlq.original_topic"] == b"order.created"
    assert (headers["dlq.partition"], headers["dlq.offset"], headers["dlq.attempts"]) == (b"2", b"41", b"3")
    assert b"database unavailable" in headers["dlq.error"]


def test_recovers_on_a_later_attempt():
    rec, dlq = Recorder(failures=1), DeadLetters()
    assert _consumer(rec, dlq).loop.process("order.created", b"o1", _raw("o1")) == "handled"
    assert len(rec.calls) == 2 and dlq.sent == []


def test_undecodable_message_is_dead_lettered_without_retrying():
    rec, dlq = Recorder(), DeadLetters()
    assert _consumer(rec, dlq).loop.process("order.created", None, b"not json") == "dead_lettered"
    assert rec.calls == [] and dlq.sent[0][3]["dlq.attempts"] == b"0"


def test_stop_during_retries_leaves_the_message_for_redelivery():
    import pytest

    rec, dlq = Recorder(failures=5), DeadLetters()
    consumer = _consumer(rec, dlq)
    consumer.loop.stop_event.set()
    with pytest.raises(RuntimeError):
        consumer.loop.process("order.created", b"o1", _raw("o1"))
    assert dlq.sent == []
