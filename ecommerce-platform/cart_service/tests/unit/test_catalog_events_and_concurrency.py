"""Cart reactions to catalog events, the abandoned-cart job, and audit M2
(concurrent cart updates no longer overwrite each other)."""
from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.domain.enums import CartStatus
from app.infrastructure.messaging.event_consumer import KafkaProductEventConsumer


def _line(service, user_id, product_id="p1"):
    return next(i for i in service.get_cart(user_id).items if i.product_id == product_id)


def test_price_change_updates_active_carts(service):
    service.add_item("u1", "p1", 1)
    service.add_item("u2", "p2", 1)

    assert service.apply_price_change("p1", Decimal("90.00")) == 1
    assert _line(service, "u1").price_snapshot == Decimal("90.00")


def test_discontinued_and_stock_flags(service):
    service.add_item("u1", "p1", 3)

    service.apply_stock_level("p1", 2)
    assert _line(service, "u1").unavailable_reason == "only 2 in stock"
    service.apply_stock_level("p1", 0)
    assert _line(service, "u1").unavailable_reason == "out_of_stock"
    service.apply_stock_level("p1", 10)
    assert _line(service, "u1").unavailable_reason is None

    service.mark_discontinued("p1")
    service.apply_stock_level("p1", 10)
    assert _line(service, "u1").unavailable_reason == "discontinued"


def test_checked_out_carts_are_not_touched(service, repo):
    service.add_item("u1", "p1", 1)
    service.mark_checked_out("u1")
    assert service.apply_price_change("p1", Decimal("1.00")) == 0


def test_consumer_routes_catalog_events(service):
    service.add_item("u1", "p1", 2)
    handle = KafkaProductEventConsumer(service)._handle_message
    handle("product.price_changed", {"product_id": "p1", "payload": {"old_price": "100.00", "new_price": "80.00"}})
    handle("product.stock_changed", {"product_id": "p1", "payload": {"delta": -9, "new_quantity": 1}})

    line = _line(service, "u1")
    assert (line.price_snapshot, line.unavailable_reason) == (Decimal("80.00"), "only 1 in stock")


def test_abandoned_job_marks_only_old_non_empty_active_carts(service, repo):
    service.add_item("u1", "p1", 1)
    service.add_item("u2", "p1", 1)
    service.add_item("u3", "p1", 1)
    service.clear_cart("u3")
    for user_id in ("u1", "u3"):
        repo._carts[user_id].updated_at = datetime.now(timezone.utc) - timedelta(days=8)

    assert service.mark_abandoned_carts() is not None
    assert [service.get_cart(u).status for u in ("u1", "u2", "u3")] == [
        CartStatus.ABANDONED, CartStatus.ACTIVE, CartStatus.ACTIVE]

    reopened = service.add_item("u1", "p2", 1)
    assert reopened.status == CartStatus.ACTIVE
    assert {i.product_id for i in reopened.items} == {"p1", "p2"}


def test_concurrent_adds_are_all_kept(service, repo):
    service.add_item("u1", "p1", 1)
    original_find = repo.find_by_user_id
    barrier = threading.Barrier(2)
    first_read = threading.local()

    def read_then_wait(user_id):
        cart = original_find(user_id)
        if not getattr(first_read, "done", False):
            first_read.done = True
            barrier.wait(timeout=5)
        return cart

    repo.find_by_user_id = read_then_wait
    threads = [threading.Thread(target=service.add_item, args=("u1", p, 1)) for p in ("p1", "p2")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    repo.find_by_user_id = original_find
    items = {i.product_id: i.quantity for i in service.get_cart("u1").items}
    assert items == {"p1": 2, "p2": 1}
