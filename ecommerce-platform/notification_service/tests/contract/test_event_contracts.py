"""Notification consumes every event in its contracts and renders an email
for each, using only fields the producers guarantee."""
from __future__ import annotations

from app.infrastructure.messaging.event_consumer import KafkaNotificationEventConsumer
from tests.contracts import example, topics_consumed_by

ORDER = ["user.registered", "order.created", "user.password_reset_requested", "user.password_reset_completed",
         "order.shipped", "order.delivered", "payment.completed", "payment.failed", "payment.refunded",
         "order.cancelled"]


def test_subscribes_to_exactly_the_contracted_topics(service):
    assert set(service.topics) == topics_consumed_by("notification_service") == set(ORDER)


def test_every_contracted_event_produces_an_email(service, sender):
    handle = KafkaNotificationEventConsumer(service)._handle_message
    for topic in ORDER:
        before = len(sender.sent)
        handle(topic, example(topic))
        assert len(sender.sent) == before + 1, f"{topic} produced no email"

    subjects = [m.subject for m in sender.sent]
    assert subjects[1].startswith("Order ") and subjects[1].endswith(" confirmed")
    assert "Payment receipt RCPT-0A1B2C3D4E5F" in subjects
    reset = next(m for m in sender.sent if m.subject.startswith("Reset"))
    assert example("user.password_reset_requested")["payload"]["reset_token"] in reset.body
