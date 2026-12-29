from __future__ import annotations

from decimal import Decimal

import pytest

from app.domain.models import ShippingAddress
from app.infrastructure.clients.cart_client import CartItemSnapshot, CartSnapshot, InMemoryCartServiceClient
from app.infrastructure.clients.product_catalog_client import InMemoryProductCatalogClient, ProductSnapshot
from app.infrastructure.messaging.event_publisher import InMemoryEventPublisher
from app.services.order_service import OrderService
from tests.fakes import InMemoryOrderRepository

ADDRESS = ShippingAddress("1 Test Street", "Pune", "MH", "411001", "IN")


@pytest.fixture
def repo():
    return InMemoryOrderRepository()


@pytest.fixture
def cart():
    c = InMemoryCartServiceClient()
    c.register(CartSnapshot("u1", [CartItemSnapshot("p1", 2)]))
    return c


@pytest.fixture
def catalog():
    c = InMemoryProductCatalogClient()
    c.register(ProductSnapshot("p1", "Phone", Decimal("100.00"), True, stock_quantity=5))
    return c


@pytest.fixture
def publisher():
    return InMemoryEventPublisher()


@pytest.fixture
def service(repo, cart, catalog, publisher):
    # Most tests drive fulfilment explicitly; auto-processing has its own tests.
    return OrderService(repo, cart, catalog, publisher, auto_processing=False, payment_timeout_minutes=30)


@pytest.fixture
def place(service):
    def _place(key=None, user="u1"):
        return service.place_order(user, ADDRESS, "CARD", idempotency_key=key)
    return _place
