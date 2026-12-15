"""Stock reservation on order events (change B)."""
from __future__ import annotations

import random
import threading

from app.domain.enums import HoldStatus, ProductStatus


def _created(order_id, *items):
    return {"event_type": "order.created", "order_id": order_id, "payload": {
        "user_id": "u1", "total_amount": "1.00", "currency": "INR", "payment_method": "CARD",
        "items": [{"product_id": pid, "name": "x", "quantity": q, "price": "1.00"} for pid, q in items]}}


def _topics(publisher):
    return [t for t, _ in publisher.published]


def test_reserves_all_items(reservations, products, make_product, publisher):
    a, b = make_product(stock=5), make_product(stock=5)
    publisher.published.clear()

    outcome = reservations.handle_order_created(_created("o1", (a.id, 2), (b.id, 5)))

    assert outcome.status == HoldStatus.RESERVED
    assert products.get_product(a.id).stock_quantity == 3
    b_after = products.get_product(b.id)
    assert (b_after.stock_quantity, b_after.status) == (0, ProductStatus.OUT_OF_STOCK)
    stock_events = [e for t, e in publisher.published if t == "product.stock_changed"]
    assert {e.product_id for e in stock_events} == {a.id, b.id}
    assert all(e.payload["order_id"] == "o1" for e in stock_events)


def test_all_or_nothing_and_publishes_failure(reservations, products, make_product, publisher):
    a, b = make_product(stock=5), make_product(stock=1)
    publisher.published.clear()

    outcome = reservations.handle_order_created(_created("o1", (a.id, 2), (b.id, 2)))

    assert outcome.status == HoldStatus.FAILED
    assert products.get_product(a.id).stock_quantity == 5
    assert products.get_product(b.id).stock_quantity == 1
    topic, event = publisher.published[-1]
    assert topic == "stock.reservation_failed"
    assert event.product_id == b.id
    assert event.payload == {"order_id": "o1", "unavailable_product_ids": [b.id]}


def test_duplicate_product_lines_are_summed(reservations, products, make_product):
    a = make_product(stock=3)
    outcome = reservations.handle_order_created(_created("o1", (a.id, 2), (a.id, 2)))
    assert outcome.status == HoldStatus.FAILED
    assert products.get_product(a.id).stock_quantity == 3


def test_redelivered_order_created_reserves_once(reservations, products, make_product):
    a = make_product(stock=5)
    reservations.handle_order_created(_created("o1", (a.id, 2)))
    reservations.handle_order_created(_created("o1", (a.id, 2)))
    assert products.get_product(a.id).stock_quantity == 3


def test_cancel_releases_once(reservations, products, make_product):
    a = make_product(stock=5)
    reservations.handle_order_created(_created("o1", (a.id, 2)))

    reservations.handle_order_released("o1")
    reservations.handle_order_released("o1")

    assert products.get_product(a.id).stock_quantity == 5


def test_release_before_reservation_blocks_the_late_reservation(reservations, products, make_product):
    a = make_product(stock=5)
    reservations.handle_order_released("o1")

    outcome = reservations.handle_order_created(_created("o1", (a.id, 2)))

    assert outcome.changed is False
    assert products.get_product(a.id).stock_quantity == 5


def test_failed_order_is_never_reserved_later(reservations, products, make_product):
    a = make_product(stock=1)
    reservations.handle_order_created(_created("o1", (a.id, 2)))
    products.adjust_stock(a.id, 10)

    reservations.handle_order_created(_created("o1", (a.id, 2)))

    assert products.get_product(a.id).stock_quantity == 11


def test_concurrent_buyers_never_oversell(reservations, products, make_product):
    a = make_product(stock=10)
    results = []

    def buy(i):
        results.append(reservations.handle_order_created(_created(f"o{i}", (a.id, 1))).status)

    threads = [threading.Thread(target=buy, args=(i,)) for i in range(20)]
    random.shuffle(threads)
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert results.count(HoldStatus.RESERVED) == 10
    assert products.get_product(a.id).stock_quantity == 0
