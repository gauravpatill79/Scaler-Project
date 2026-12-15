"""The stock consumer retries a failing message before giving up, and
routes order events to the reservation service."""
from __future__ import annotations

import json

from app.infrastructure.messaging import event_consumer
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


def _raw(order_id):
    return json.dumps({"event_type": "x", "order_id": order_id, "payload": {"items": []}}).encode()


def test_routes_created_cancelled_and_payment_failed(monkeypatch):
    rec = Recorder()
    consumer = KafkaStockEventConsumer(rec)
    consumer._handle_with_retries("order.created", _raw("o1"))
    consumer._handle_with_retries("order.cancelled", _raw("o2"))
    consumer._handle_with_retries("order.payment_failed", _raw("o3"))
    assert rec.calls == [("created", "o1"), ("released", "o2"), ("released", "o3")]


def test_retries_three_times_then_gives_up(monkeypatch):
    monkeypatch.setattr(event_consumer.time, "sleep", lambda _: None)
    rec = Recorder(failures=5)
    KafkaStockEventConsumer(rec)._handle_with_retries("order.created", _raw("o1"))
    assert len(rec.calls) == 3


def test_recovers_on_a_later_attempt(monkeypatch):
    monkeypatch.setattr(event_consumer.time, "sleep", lambda _: None)
    rec = Recorder(failures=1)
    KafkaStockEventConsumer(rec)._handle_with_retries("order.created", _raw("o1"))
    assert len(rec.calls) == 2
