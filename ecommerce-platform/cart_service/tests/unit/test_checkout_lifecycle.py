"""Regression tests for audit item 1: a checked-out cart must not carry its
items into the next order."""
from __future__ import annotations

from app.domain.enums import CartStatus


def test_checkout_empties_the_cart(service):
    service.add_item("u1", "p1", 1)
    service.mark_checked_out("u1")

    cart = service.get_cart("u1")
    assert cart.items == []
    assert cart.status == CartStatus.CHECKED_OUT


def test_add_after_checkout_starts_a_fresh_active_cart(service):
    service.add_item("u1", "p1", 1)
    service.mark_checked_out("u1")

    cart = service.add_item("u1", "p2", 1)

    assert [i.product_id for i in cart.items] == ["p2"]
    assert cart.status == CartStatus.ACTIVE


def test_checked_out_event_reports_the_items_that_were_checked_out(service, publisher):
    service.add_item("u1", "p1", 2)
    service.mark_checked_out("u1")

    topic, event = publisher.published[-1]
    assert topic == "cart.checked_out"
    assert event.payload == {"item_count": 2, "subtotal": "200.00"}
