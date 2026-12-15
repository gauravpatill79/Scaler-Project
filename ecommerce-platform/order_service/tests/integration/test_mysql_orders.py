from __future__ import annotations

import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import pytest

from app.domain.enums import OrderStatus
from app.domain.exceptions import ConcurrentOrderUpdateError
from app.domain.models import Order, OrderItem, ShippingAddress
from app.infrastructure.clients.cart_client import CartItemSnapshot, CartSnapshot, InMemoryCartServiceClient
from app.infrastructure.clients.product_catalog_client import InMemoryProductCatalogClient, ProductSnapshot
from app.infrastructure.messaging.event_publisher import InMemoryEventPublisher
from app.repository.mysql_repository import MySQLOrderRepository
from app.services.order_service import OrderService

pytestmark = pytest.mark.integration
ADDRESS = ShippingAddress("1 Test Street", "Pune", "MH", "411001", "IN")


@pytest.fixture
def repo(mysql_database):
    return MySQLOrderRepository()


def _order(user="u1"):
    return Order(user_id=user, items=[OrderItem("p1", "Phone", Decimal("10.00"), 2)], address=ADDRESS,
                 payment_method="CARD")


def test_round_trip_and_aware_datetimes(repo):
    order = _order()
    repo.add(order)
    loaded = repo.find_by_id(order.id)
    assert loaded.total() == Decimal("20.00")
    assert loaded.created_at.tzinfo is not None


def test_stale_transition_is_rejected(repo):
    order = _order()
    repo.add(order)
    stale = repo.find_by_id(order.id)

    fresh = repo.find_by_id(order.id)
    fresh.transition_to(OrderStatus.CANCELLED)
    repo.transition(fresh, OrderStatus.PENDING_PAYMENT)

    stale.transition_to(OrderStatus.PAID)
    with pytest.raises(ConcurrentOrderUpdateError):
        repo.transition(stale, OrderStatus.PENDING_PAYMENT)
    assert repo.find_by_id(order.id).status == OrderStatus.CANCELLED


def test_concurrent_submits_with_one_key_create_one_order(repo):
    user = f"user-{uuid.uuid4().hex[:8]}"
    cart = InMemoryCartServiceClient()
    cart.register(CartSnapshot(user, [CartItemSnapshot("p1", 1)]))
    catalog = InMemoryProductCatalogClient()
    catalog.register(ProductSnapshot("p1", "Phone", Decimal("10.00"), True, stock_quantity=5))
    publisher = InMemoryEventPublisher()
    service = OrderService(repo, cart, catalog, publisher)
    barrier = threading.Barrier(8)

    def submit(_):
        barrier.wait(timeout=10)
        return service.place_order(user, ADDRESS, "UPI", idempotency_key="double-click").id

    with ThreadPoolExecutor(8) as pool:
        ids = set(pool.map(submit, range(8)))

    assert len(ids) == 1
    assert len(repo.find_by_user(user)) == 1
    assert [t for t, _ in publisher.published].count("order.created") == 1
