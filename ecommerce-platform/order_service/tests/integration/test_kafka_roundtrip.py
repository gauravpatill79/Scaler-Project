"""Publishing and consuming through a real Kafka broker (KAFKA_BOOTSTRAP_SERVERS,
default localhost:9092): an order event survives the round trip in the
contract shape, and a failing message is dead-lettered with its origin."""
from __future__ import annotations

import json
import threading
import uuid

import pytest

from app.domain.enums import OrderEventType
from app.infrastructure.messaging.consumer_loop import ConsumerLoop, dead_letter_topic
from app.infrastructure.messaging.event_publisher import KafkaEventPublisher, OrderEvent
from tests.contracts import assert_conforms

pytestmark = pytest.mark.integration
BOOTSTRAP = "localhost:9092"


@pytest.fixture
def topics():
    from confluent_kafka.admin import AdminClient, NewTopic

    admin = AdminClient({"bootstrap.servers": BOOTSTRAP})
    suffix = uuid.uuid4().hex[:8]
    group = f"it-group-{suffix}"
    names = [f"it.order.created.{suffix}", dead_letter_topic(group)]
    for future in admin.create_topics([NewTopic(n, num_partitions=1, replication_factor=1) for n in names]).values():
        future.result(timeout=30)
    yield names[0], group
    for future in admin.delete_topics(names).values():
        future.result(timeout=30)


def _run_until(loop: ConsumerLoop, done: threading.Event):
    thread = threading.Thread(target=loop.run, daemon=True)
    thread.start()
    assert done.wait(timeout=60), "nothing consumed within 60 s"
    loop.stop_event.set()
    thread.join(timeout=30)


def test_published_event_is_consumed_in_contract_shape_and_failures_dead_letter(topics):
    topic, group = topics
    event = OrderEvent(OrderEventType.ORDER_CREATED, str(uuid.uuid4()), {
        "user_id": str(uuid.uuid4()), "total_amount": "10.00", "currency": "INR", "payment_method": "UPI",
        "items": [{"product_id": str(uuid.uuid4()), "name": "Phone", "quantity": 1, "price": "10.00"}]})
    publisher = KafkaEventPublisher(BOOTSTRAP)
    publisher.publish(topic, event)
    publisher.publish(topic, OrderEvent(OrderEventType.ORDER_CREATED, "poison", {}))

    received, done = [], threading.Event()

    def handler(_topic, message):
        if message["order_id"] == "poison":
            raise RuntimeError("cannot process")
        received.append(message)

    loop = ConsumerLoop([topic], group, handler, BOOTSTRAP, backoff_seconds=0)
    dead = []
    original = loop._send_to_dead_letter

    def record_and_send(*args, **kwargs):
        original(*args, **kwargs)
        dead.append(args[0])
        done.set()

    loop._send_to_dead_letter = record_and_send
    _run_until(loop, done)

    assert [m["order_id"] for m in received] == [event.order_id]
    assert_conforms(received[0], "order.created")
    assert dead == [topic]

    from confluent_kafka import Consumer

    reader = Consumer({"bootstrap.servers": BOOTSTRAP, "group.id": f"{group}-reader", "auto.offset.reset": "earliest"})
    reader.subscribe([dead_letter_topic(group)])
    message = None
    for _ in range(30):
        message = reader.poll(1.0)
        if message is not None and not message.error():
            break
    reader.close()
    headers = dict(message.headers())
    assert json.loads(message.value())["order_id"] == "poison"
    assert headers["dlq.original_topic"].decode() == topic and headers["dlq.attempts"] == b"3"
