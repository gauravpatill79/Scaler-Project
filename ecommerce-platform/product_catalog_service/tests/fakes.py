from __future__ import annotations

import copy
import threading
from decimal import Decimal

from app.domain.enums import HoldStatus, ProductStatus
from app.domain.exceptions import CategoryNotFoundError, DuplicateSkuError
from app.domain.models import Category, Product, ReservationOutcome
from app.repository.interfaces import CategoryRepository, ProductRepository, StockReservationRepository


def _apply_delta(product: Product, delta: int) -> bool:
    new_quantity = product.stock_quantity + delta
    if new_quantity < 0:
        return False
    if product.status == ProductStatus.ACTIVE and new_quantity == 0:
        product.status = ProductStatus.OUT_OF_STOCK
    elif product.status == ProductStatus.OUT_OF_STOCK and new_quantity > 0:
        product.status = ProductStatus.ACTIVE
    product.stock_quantity = new_quantity
    return True


class InMemoryCatalog(ProductRepository, StockReservationRepository, CategoryRepository):
    """Products, holds and categories behind one lock, mirroring the
    single-transaction semantics of the MySQL repositories."""

    def __init__(self):
        self.lock = threading.RLock()
        self.products: dict[str, Product] = {}
        self.categories: dict[str, Category] = {}
        self.holds: dict[str, tuple[HoldStatus, dict[str, int]]] = {}

    # categories
    def save(self, category: Category) -> None:
        self.categories[category.id] = copy.deepcopy(category)

    def find_children(self, parent_id):
        return [c for c in self.categories.values() if c.parent_id == parent_id]

    # products
    def add(self, product: Product) -> None:
        with self.lock:
            if any(p.sku == product.sku for p in self.products.values()):
                raise DuplicateSkuError(product.sku)
            if product.category_id not in self.categories:
                raise CategoryNotFoundError(product.category_id)
            self.products[product.id] = copy.deepcopy(product)

    def find_by_id(self, product_id: str):
        with self.lock:
            if product_id in self.products:
                return copy.deepcopy(self.products[product_id])
            category = self.categories.get(product_id)
            return copy.deepcopy(category) if category else None

    def find_by_sku(self, sku):
        return next((copy.deepcopy(p) for p in self.products.values() if p.sku == sku), None)

    def find_by_category(self, category_id, limit=50, offset=0):
        return [copy.deepcopy(p) for p in self.products.values() if p.category_id == category_id][offset:offset + limit]

    def exists_by_sku(self, sku):
        return self.find_by_sku(sku) is not None

    def update_price(self, product_id: str, price: Decimal) -> bool:
        with self.lock:
            product = self.products.get(product_id)
            if product is None:
                return False
            product.price = price
            return True

    def adjust_stock(self, product_id: str, delta: int) -> bool:
        with self.lock:
            product = self.products.get(product_id)
            return product is not None and _apply_delta(product, delta)

    def publish(self, product_id: str) -> bool:
        with self.lock:
            product = self.products.get(product_id)
            if product is None:
                return False
            product.status = ProductStatus.ACTIVE if product.stock_quantity > 0 else ProductStatus.OUT_OF_STOCK
            return True

    def discontinue(self, product_id: str) -> bool:
        with self.lock:
            product = self.products.get(product_id)
            if product is None:
                return False
            product.status = ProductStatus.DISCONTINUED
            return True

    # reservations
    def reserve(self, order_id: str, quantities: dict[str, int]) -> ReservationOutcome:
        with self.lock:
            if order_id in self.holds:
                status, held = self.holds[order_id]
                return ReservationOutcome(order_id, status, False, dict(held))
            unavailable = tuple(
                pid for pid in sorted(quantities)
                if (p := self.products.get(pid)) is None or p.status != ProductStatus.ACTIVE
                or p.stock_quantity < quantities[pid]
            )
            if unavailable:
                self.holds[order_id] = (HoldStatus.FAILED, {})
                return ReservationOutcome(order_id, HoldStatus.FAILED, True, {}, unavailable)
            for pid in sorted(quantities):
                _apply_delta(self.products[pid], -quantities[pid])
            self.holds[order_id] = (HoldStatus.RESERVED, dict(quantities))
            return ReservationOutcome(order_id, HoldStatus.RESERVED, True, dict(quantities))

    def release(self, order_id: str) -> ReservationOutcome:
        with self.lock:
            if order_id not in self.holds:
                self.holds[order_id] = (HoldStatus.RELEASED, {})
                return ReservationOutcome(order_id, HoldStatus.RELEASED, False)
            status, held = self.holds[order_id]
            if status != HoldStatus.RESERVED:
                return ReservationOutcome(order_id, status, False)
            for pid in sorted(held):
                _apply_delta(self.products[pid], held[pid])
            self.holds[order_id] = (HoldStatus.RELEASED, held)
            return ReservationOutcome(order_id, HoldStatus.RELEASED, True, dict(held))
