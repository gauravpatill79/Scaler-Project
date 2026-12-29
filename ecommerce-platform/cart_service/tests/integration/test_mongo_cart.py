"""Cart persistence against a real MongoDB: optimistic versioning, the
unique user_id index, and the catalog/abandonment queries."""
from __future__ import annotations

import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.domain.enums import CartStatus
from app.domain.exceptions import ConcurrentCartUpdateError
from app.domain.models import Cart
from app.infrastructure.cache.redis_cache import InMemoryCartCache
from app.infrastructure.clients.product_catalog_client import InMemoryProductCatalogClient, ProductSnapshot
from app.infrastructure.messaging.event_publisher import InMemoryEventPublisher
from app.repository.mongo_repository import MongoCartRepository
from app.services.cart_service import CartService

pytestmark = pytest.mark.integration


@pytest.fixture
def repo(mongo_database):
    return MongoCartRepository()


@pytest.fixture
def service(repo):
    catalog = InMemoryProductCatalogClient()
    for pid in ("p1", "p2", "p3", "p4"):
        catalog.register(ProductSnapshot(pid, pid.upper(), Decimal("10.00"), "INR", True, stock_quantity=100))
    return CartService(repo, InMemoryCartCache(), catalog, InMemoryEventPublisher(), abandon_after_days=7)


def _user():
    return f"u-{uuid.uuid4().hex[:8]}"


def test_stale_save_is_rejected(repo):
    user = _user()
    cart = Cart(user_id=user)
    repo.save(cart)
    first, second = repo.find_by_user_id(user), repo.find_by_user_id(user)
    first.add_item("p1", "P1", Decimal("1.00"), 1)
    repo.save(first)
    second.add_item("p2", "P2", Decimal("1.00"), 1)
    with pytest.raises(ConcurrentCartUpdateError):
        repo.save(second)


def test_second_cart_for_the_same_user_is_rejected(repo):
    user = _user()
    repo.save(Cart(user_id=user))
    with pytest.raises(ConcurrentCartUpdateError):
        repo.save(Cart(user_id=user))


def test_concurrent_adds_are_all_kept(service):
    user = _user()
    barrier = threading.Barrier(4)

    def add(pid):
        barrier.wait(timeout=10)
        service.add_item(user, pid, 1)

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(add, ["p1", "p2", "p3", "p4"]))

    assert {i.product_id for i in service.get_cart(user).items} == {"p1", "p2", "p3", "p4"}


def test_price_change_and_abandonment_queries(service, repo, mongo_database):
    active, stale = _user(), _user()
    service.add_item(active, "p1", 1)
    service.add_item(stale, "p1", 1)
    mongo_database.carts.update_one({"user_id": stale},
                                    {"$set": {"updated_at": datetime.now(timezone.utc) - timedelta(days=8)}})

    assert service.apply_price_change("p1", Decimal("12.50")) >= 2
    assert repo.find_by_user_id(active).items[0].price_snapshot == Decimal("12.50")

    mongo_database.carts.update_one({"user_id": stale},
                                    {"$set": {"updated_at": datetime.now(timezone.utc) - timedelta(days=8)}})
    service.mark_abandoned_carts()
    assert repo.find_by_user_id(stale).status == CartStatus.ABANDONED
    assert repo.find_by_user_id(active).status == CartStatus.ACTIVE
