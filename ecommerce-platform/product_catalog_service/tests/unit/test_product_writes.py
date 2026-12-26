"""Product writes do not overwrite concurrent changes or other products."""
from __future__ import annotations

from decimal import Decimal

import pytest

from app.domain.enums import ProductStatus
from app.domain.exceptions import CategoryNotFoundError, DuplicateSkuError, InsufficientStockError


def test_price_update_does_not_overwrite_a_concurrent_stock_change(products, catalog, make_product):
    product = make_product(stock=10)
    original = catalog.update_price

    def price_update_racing_a_reservation(product_id, price):
        catalog.adjust_stock(product_id, -3)
        return original(product_id, price)

    catalog.update_price = price_update_racing_a_reservation
    updated = products.update_price(product.id, Decimal("120.00"))

    assert updated.price == Decimal("120.00")
    assert updated.stock_quantity == 7


def test_publish_does_not_overwrite_a_concurrent_stock_change(products, catalog, make_product):
    product = make_product(stock=10)
    original = catalog.publish

    def publish_racing_a_reservation(product_id):
        catalog.adjust_stock(product_id, -10)
        return original(product_id)

    catalog.publish = publish_racing_a_reservation
    published = products.publish_product(product.id)

    assert published.stock_quantity == 0
    assert published.status == ProductStatus.OUT_OF_STOCK


def test_stock_cannot_go_negative(products, make_product):
    product = make_product(stock=2)
    with pytest.raises(InsufficientStockError):
        products.adjust_stock(product.id, -3)
    assert products.get_product(product.id).stock_quantity == 2


def test_stock_changes_toggle_active_and_out_of_stock(products, make_product):
    product = make_product(stock=1)
    assert products.adjust_stock(product.id, -1).status == ProductStatus.OUT_OF_STOCK
    assert products.adjust_stock(product.id, 5).status == ProductStatus.ACTIVE


def test_duplicate_sku_never_modifies_the_existing_product(products, catalog):
    first = products.create_product("SKU-1", "Original", Decimal("10.00"), "c1")
    catalog.exists_by_sku = lambda sku: False

    with pytest.raises(DuplicateSkuError):
        products.create_product("SKU-1", "Impostor", Decimal("1.00"), "c1")

    assert products.get_product(first.id).name == "Original"


def test_unknown_category_is_a_404_not_a_500(products):
    with pytest.raises(CategoryNotFoundError):
        products.create_product("SKU-9", "Phone", Decimal("10.00"), "missing")


def test_discontinue_removes_from_search_and_publishes(products, indexer, publisher, make_product):
    product = make_product(stock=1)
    products.discontinue_product(product.id)
    assert products.get_product(product.id).status == ProductStatus.DISCONTINUED
    assert indexer.search("Phone") == []
    assert publisher.published[-1][0] == "product.discontinued"
