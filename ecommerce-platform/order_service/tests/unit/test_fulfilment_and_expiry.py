"""Decision 5 (paid orders move to PROCESSING automatically) and audit item
6 (unpaid orders expire, releasing stock and blocking late charges)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.domain.enums import OrderStatus
from app.services.order_service import OrderService
from tests.conftest import ADDRESS


def _topics(publisher):
    return [t for t, _ in publisher.published]


def _auto(repo, cart, catalog, publisher, **kw):
    return OrderService(repo, cart, catalog, publisher, auto_processing=True, payment_timeout_minutes=30, **kw)


def test_payment_moves_order_to_processing(repo, cart, catalog, publisher):
    service = _auto(repo, cart, catalog, publisher)
    order = service.place_order("u1", ADDRESS, "CARD")

    assert service.handle_payment_confirmed(order.id).status == OrderStatus.PROCESSING
    assert _topics(publisher)[-2:] == ["order.paid", "order.processing"]


def test_redelivered_confirmation_is_a_no_op(repo, cart, catalog, publisher):
    service = _auto(repo, cart, catalog, publisher)
    order = service.place_order("u1", ADDRESS, "CARD")
    service.handle_payment_confirmed(order.id)
    count = len(publisher.published)

    assert service.handle_payment_confirmed(order.id).status == OrderStatus.PROCESSING
    assert len(publisher.published) == count


def test_order_left_paid_by_an_interrupted_delivery_is_completed(repo, cart, catalog, publisher):
    manual = OrderService(repo, cart, catalog, publisher, auto_processing=False)
    order = manual.place_order("u1", ADDRESS, "CARD")
    manual.handle_payment_confirmed(order.id)

    assert _auto(repo, cart, catalog, publisher).handle_payment_confirmed(order.id).status == OrderStatus.PROCESSING


def _age(repo, order_id, minutes):
    repo.orders[order_id].created_at = datetime.now(timezone.utc) - timedelta(minutes=minutes)


def test_expires_only_old_unpaid_orders(service, repo, cart, publisher, place):
    from app.infrastructure.clients.cart_client import CartItemSnapshot, CartSnapshot

    old = place()
    cart.register(CartSnapshot("u1", [CartItemSnapshot("p1", 1)]))
    fresh = place()
    cart.register(CartSnapshot("u1", [CartItemSnapshot("p1", 1)]))
    paid = place()
    service.handle_payment_confirmed(paid.id)
    for order_id in (old.id, paid.id):
        _age(repo, order_id, 31)
    _age(repo, fresh.id, 5)

    assert service.expire_unpaid_orders() is not None

    assert repo.find_by_id(old.id).status == OrderStatus.CANCELLED
    assert repo.find_by_id(fresh.id).status == OrderStatus.PENDING_PAYMENT
    assert repo.find_by_id(paid.id).status == OrderStatus.PAID
    cancelled = [e.order_id for t, e in publisher.published if t == "order.cancelled"]
    assert cancelled == [old.id]
    assert service.expire_unpaid_orders() is None


def test_expiry_skips_an_order_paid_concurrently(service, repo, place):
    order = place()
    _age(repo, order.id, 31)
    stale_scan = repo.find_pending_payment_before

    def scan_then_payment_arrives(cutoff, limit):
        rows = stale_scan(cutoff, limit)
        service.handle_payment_confirmed(order.id)
        return rows

    repo.find_pending_payment_before = scan_then_payment_arrives

    assert service.expire_unpaid_orders() is None
    assert repo.find_by_id(order.id).status == OrderStatus.PAID
