from __future__ import annotations

from decimal import Decimal

import pytest

from app.domain.enums import OrderStatus
from app.domain.exceptions import ConcurrentOrderUpdateError, ProductNotPurchasableError
from app.infrastructure.clients.product_catalog_client import ProductSnapshot


def _topics(publisher):
    return [t for t, _ in publisher.published]


def test_stale_transition_cannot_overwrite_a_concurrent_cancel(service, repo, place):
    """Audit H3: a consumer that read PENDING_PAYMENT must not turn a
    cancelled order into PAID."""
    order = place()
    stale = repo.find_by_id(order.id)
    service.cancel_order(order.id)

    stale.transition_to(OrderStatus.PAID)
    with pytest.raises(ConcurrentOrderUpdateError):
        repo.transition(stale, OrderStatus.PENDING_PAYMENT)
    assert repo.find_by_id(order.id).status == OrderStatus.CANCELLED


def test_same_idempotency_key_returns_the_same_order(service, repo, place, publisher):
    first = place(key="k-1")
    second = place(key="k-1")

    assert first.id == second.id
    assert len(repo.orders) == 1
    assert _topics(publisher).count("order.created") == 1


def test_idempotency_key_race_returns_the_winner(service, repo, place):
    first = place(key="k-1")
    real_lookup = repo.find_by_idempotency_key
    calls = []

    def miss_first_lookup(user_id, key):
        calls.append(key)
        return None if len(calls) == 1 else real_lookup(user_id, key)

    repo.find_by_idempotency_key = miss_first_lookup

    second = place(key="k-1")

    assert second.id == first.id
    assert len(repo.orders) == 1


def test_keys_are_scoped_per_user(cart, place):
    from app.infrastructure.clients.cart_client import CartItemSnapshot, CartSnapshot

    cart.register(CartSnapshot("u2", [CartItemSnapshot("p1", 1)]))
    assert place(key="k-1").id != place(key="k-1", user="u2").id


def test_quantity_above_stock_is_rejected_at_checkout(catalog, place):
    catalog.register(ProductSnapshot("p1", "Phone", Decimal("100.00"), True, stock_quantity=1))
    with pytest.raises(ProductNotPurchasableError):
        place()


def test_stock_reservation_failure_cancels_the_order(service, place, publisher):
    order = place()
    service.handle_payment_confirmed(order.id)

    cancelled = service.handle_stock_reservation_failed(order.id)

    assert cancelled.status == OrderStatus.CANCELLED
    assert _topics(publisher)[-1] == "order.cancelled"


def test_stock_reservation_failure_for_a_cancelled_order_is_ignored(service, place, publisher):
    order = place()
    service.cancel_order(order.id)
    count = len(publisher.published)

    assert service.handle_stock_reservation_failed(order.id).status == OrderStatus.CANCELLED
    assert len(publisher.published) == count


def test_payment_confirmation_for_a_cancelled_order_is_a_no_op(service, place):
    order = place()
    service.cancel_order(order.id)

    assert service.handle_payment_confirmed(order.id).status == OrderStatus.CANCELLED


def test_order_history_is_recorded(service, repo, place):
    order = place()
    service.handle_payment_confirmed(order.id)
    transitions = [(f, t) for o, f, t in repo.history if o == order.id]
    assert transitions == [(None, "PENDING_PAYMENT"), ("PENDING_PAYMENT", "PAID")]
