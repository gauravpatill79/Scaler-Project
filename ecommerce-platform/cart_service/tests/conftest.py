from __future__ import annotations

from decimal import Decimal

import pytest

from app.infrastructure.cache.redis_cache import InMemoryCartCache
from app.infrastructure.clients.product_catalog_client import InMemoryProductCatalogClient, ProductSnapshot
from app.infrastructure.messaging.event_publisher import InMemoryEventPublisher
from app.services.cart_service import CartService
from tests.fakes import InMemoryCartRepository


@pytest.fixture
def catalog() -> InMemoryProductCatalogClient:
    client = InMemoryProductCatalogClient()
    client.register(ProductSnapshot("p1", "Phone", Decimal("100.00"), "INR", True, stock_quantity=5))
    client.register(ProductSnapshot("p2", "Case", Decimal("10.00"), "INR", True, stock_quantity=5))
    return client


@pytest.fixture
def publisher() -> InMemoryEventPublisher:
    return InMemoryEventPublisher()


@pytest.fixture
def repo() -> InMemoryCartRepository:
    return InMemoryCartRepository()


@pytest.fixture
def service(repo, catalog, publisher) -> CartService:
    return CartService(repo, InMemoryCartCache(), catalog, publisher)
