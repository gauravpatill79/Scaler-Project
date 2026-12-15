from __future__ import annotations

from decimal import Decimal

import pytest

from app.domain.models import Category
from app.infrastructure.messaging.event_publisher import InMemoryEventPublisher
from app.infrastructure.search.elasticsearch_adapter import InMemorySearchIndexer
from app.services.product_service import ProductService
from app.services.stock_reservation_service import StockReservationService
from tests.fakes import InMemoryCatalog


@pytest.fixture
def catalog() -> InMemoryCatalog:
    c = InMemoryCatalog()
    c.save(Category(id="c1", name="Phones", slug="phones"))
    return c


@pytest.fixture
def publisher():
    return InMemoryEventPublisher()


@pytest.fixture
def indexer():
    return InMemorySearchIndexer()


@pytest.fixture
def products(catalog, indexer, publisher) -> ProductService:
    return ProductService(catalog, indexer, publisher)


@pytest.fixture
def reservations(catalog, indexer, publisher) -> StockReservationService:
    return StockReservationService(catalog, catalog, indexer, publisher)


@pytest.fixture
def make_product(products):
    def make(stock: int = 10, sku: str | None = None, price: str = "100.00"):
        p = products.create_product(sku or f"SKU-{len(products._repo.products)}", "Phone", Decimal(price), "c1")
        if stock:
            products.adjust_stock(p.id, stock)
        return products.publish_product(p.id)
    return make
