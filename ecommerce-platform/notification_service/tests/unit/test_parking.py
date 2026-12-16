"""Audit item 11: events whose recipient is not known yet are parked and
delivered when the contact arrives, instead of being dropped."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.domain.models import OrderContact, UserContact


def _ev(topic, **fields):
    return {"event_type": topic, "occurred_at": fields.pop("at", "2026-12-16T00:00:00+00:00"), **fields}


REGISTERED = _ev("user.registered", user_id="u1", payload={"email": "u1@example.com"})
ORDER_CREATED = _ev("order.created", order_id="o1", payload={
    "user_id": "u1", "total_amount": "10.00", "currency": "INR", "payment_method": "CARD",
    "items": [{"product_id": "p1", "name": "Phone", "quantity": 1, "price": "10.00"}]})
SHIPPED = _ev("order.shipped", order_id="o1", payload={"tracking_number": "T1"})
PAID = _ev("payment.completed", payment_id="pay1", payload={
    "order_id": "o1", "amount": "10.00", "currency": "INR", "method": "CARD",
    "gateway_reference": "CARD-1", "receipt_number": "RCPT-1"})


def _subjects(sender):
    return [m.subject for m in sender.sent]


def test_order_event_before_order_created_is_delivered_later(service, sender):
    service.handle_event("user.registered", REGISTERED)
    assert service.handle_event("order.shipped", SHIPPED) is None
    assert service.handle_event("payment.completed", PAID) is None

    service.handle_event("order.created", ORDER_CREATED)

    assert set(_subjects(sender)) == {"Welcome to Ecommerce Platform", "Order o1 confirmed",
                                      "Order o1 has shipped", "Payment receipt RCPT-1"}


def test_order_known_but_user_unknown_waits_for_the_user(service, sender):
    service.handle_event("order.created", ORDER_CREATED)
    service.handle_event("order.shipped", SHIPPED)
    assert sender.sent == []

    service.handle_event("user.registered", REGISTERED)

    assert "Order o1 has shipped" in _subjects(sender)
    assert "Order o1 confirmed" in _subjects(sender)


def test_redelivered_event_is_parked_and_delivered_once(service, sender):
    service.handle_event("order.shipped", SHIPPED)
    service.handle_event("order.shipped", SHIPPED)
    service.handle_event("user.registered", REGISTERED)
    service.handle_event("order.created", ORDER_CREATED)

    assert _subjects(sender).count("Order o1 has shipped") == 1


def test_periodic_job_delivers_stragglers_and_drops_expired(service, sender):
    service.handle_event("order.shipped", SHIPPED)
    stale = _ev("order.delivered", order_id="o-gone")
    service.handle_event("order.delivered", stale)
    old = next(p for p in service._parked.rows.values() if p.waiting_for == "order:o-gone")
    old.parked_at = datetime.now(timezone.utc) - timedelta(hours=73)
    # Contacts recorded without a release scan, as if the event parked
    # after its contact's scan had already run.
    service._contacts.save_order_contact(OrderContact("o1", "u1"))
    service._contacts.save_user_contact(UserContact("u1", "u1@example.com"))

    assert service.process_parked() == "delivered 1, dropped 1 parked events"
    assert _subjects(sender) == ["Order o1 has shipped"]
    assert service._parked.rows == {}
