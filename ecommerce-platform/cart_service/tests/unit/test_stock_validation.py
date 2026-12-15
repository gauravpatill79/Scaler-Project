"""Regression tests for audit item 2: add-to-cart validates the requested
quantity against available stock, not only stock > 0. Stock reservation at
order time remains the authoritative check; this rejects obviously
unfulfillable requests early."""
from __future__ import annotations

import pytest

from app.domain.exceptions import ProductUnavailableError


def test_add_more_than_available_is_rejected(service):
    with pytest.raises(ProductUnavailableError):
        service.add_item("u1", "p1", 6)


def test_cumulative_quantity_is_checked(service):
    service.add_item("u1", "p1", 3)
    with pytest.raises(ProductUnavailableError):
        service.add_item("u1", "p1", 3)


def test_update_quantity_above_stock_is_rejected(service):
    service.add_item("u1", "p1", 1)
    with pytest.raises(ProductUnavailableError):
        service.update_quantity("u1", "p1", 6)


def test_add_within_stock_is_accepted(service):
    assert service.add_item("u1", "p1", 5).items[0].quantity == 5
