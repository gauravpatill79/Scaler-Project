"""Stock correctness against a real MySQL: no oversell, no deadlock, no lost
update between catalog edits and reservations."""
from __future__ import annotations

import random
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import pytest

from app.domain.enums import HoldStatus, ProductStatus
from app.domain.models import Category
from app.infrastructure.messaging.event_publisher import InMemoryEventPublisher
from app.infrastructure.search.elasticsearch_adapter import InMemorySearchIndexer
from app.repository.mysql_repository import (
    MySQLCategoryRepository,
    MySQLProductRepository,
    MySQLStockReservationRepository,
)
from app.services.product_service import ProductService

pytestmark = pytest.mark.integration
WORKERS = 8


@pytest.fixture
def env(mysql_database):
    categories = MySQLCategoryRepository()
    category = Category(name="IT", slug=f"it-{uuid.uuid4().hex[:8]}")
    categories.save(category)
    products = ProductService(MySQLProductRepository(), InMemorySearchIndexer(), InMemoryEventPublisher())

    def make(stock):
        p = products.create_product(f"IT-{uuid.uuid4().hex[:10]}", "Widget", Decimal("10.00"), category.id)
        products.adjust_stock(p.id, stock)
        return products.publish_product(p.id)

    return products, MySQLStockReservationRepository(), make


def test_twenty_buyers_for_ten_units(env):
    products, holds, make = env
    product = make(10)
    barrier = threading.Barrier(WORKERS)

    def buy(i):
        if i < WORKERS:
            barrier.wait(timeout=10)
        return holds.reserve(str(uuid.uuid4()), {product.id: 1}).status

    with ThreadPoolExecutor(WORKERS) as pool:
        statuses = list(pool.map(buy, range(20)))

    assert statuses.count(HoldStatus.RESERVED) == 10
    assert statuses.count(HoldStatus.FAILED) == 10
    final = products.get_product(product.id)
    assert (final.stock_quantity, final.status) == (0, ProductStatus.OUT_OF_STOCK)


def test_opposite_order_multi_item_reservations_do_not_deadlock(env):
    products, holds, make = env
    a, b = make(1000), make(1000)
    random.seed(3)

    def order(i):
        items = {a.id: 1, b.id: 1} if i % 2 else {b.id: 1, a.id: 1}
        return holds.reserve(str(uuid.uuid4()), items).status

    with ThreadPoolExecutor(WORKERS) as pool:
        statuses = list(pool.map(order, range(200)))

    assert statuses.count(HoldStatus.RESERVED) == 200
    assert products.get_product(a.id).stock_quantity == 800
    assert products.get_product(b.id).stock_quantity == 800


def test_price_updates_and_publishes_do_not_lose_reservations(env):
    products, holds, make = env
    product = make(100)

    def work(i):
        if i % 3 == 0:
            products.update_price(product.id, Decimal(f"{10 + i}.00"))
        elif i % 3 == 1:
            products.publish_product(product.id)
        else:
            holds.reserve(str(uuid.uuid4()), {product.id: 1})

    with ThreadPoolExecutor(WORKERS) as pool:
        list(pool.map(work, range(150)))

    assert products.get_product(product.id).stock_quantity == 100 - 50


def test_redelivery_cancel_and_tombstone(env):
    products, holds, make = env
    product = make(5)
    order_id = str(uuid.uuid4())

    assert holds.reserve(order_id, {product.id: 2}).changed
    assert not holds.reserve(order_id, {product.id: 2}).changed
    assert holds.release(order_id).changed
    assert not holds.release(order_id).changed
    assert products.get_product(product.id).stock_quantity == 5

    late = str(uuid.uuid4())
    holds.release(late)
    assert holds.reserve(late, {product.id: 1}).changed is False
    assert products.get_product(product.id).stock_quantity == 5


def test_admin_decrement_below_zero_is_refused_without_sql_error(env):
    products, _, make = env
    from app.domain.exceptions import InsufficientStockError

    product = make(2)
    with pytest.raises(InsufficientStockError):
        products.adjust_stock(product.id, -3)
    assert products.get_product(product.id).stock_quantity == 2
