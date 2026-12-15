from __future__ import annotations

from abc import ABC, abstractmethod
from decimal import Decimal

from app.domain.models import Category, Product, ReservationOutcome


class ProductRepository(ABC):
    """Writes are narrow, atomic statements rather than whole-row saves: a
    whole-row save of a product read earlier would overwrite stock changed
    by a concurrent reservation in between."""

    @abstractmethod
    def add(self, product: Product) -> None:
        """Inserts a new product with its images and specifications. Raises
        DuplicateSkuError or CategoryNotFoundError; never updates a row."""

    @abstractmethod
    def update_price(self, product_id: str, price: Decimal) -> bool: ...

    @abstractmethod
    def adjust_stock(self, product_id: str, delta: int) -> bool:
        """Applies the delta atomically; returns False, changing nothing, if
        the product is missing or stock would go below zero. ACTIVE and
        OUT_OF_STOCK follow the resulting quantity."""

    @abstractmethod
    def publish(self, product_id: str) -> bool: ...

    @abstractmethod
    def discontinue(self, product_id: str) -> bool: ...

    @abstractmethod
    def find_by_id(self, product_id: str) -> Product | None: ...

    @abstractmethod
    def find_by_sku(self, sku: str) -> Product | None: ...

    @abstractmethod
    def find_by_category(self, category_id: str, limit: int = 50, offset: int = 0) -> list[Product]: ...

    @abstractmethod
    def exists_by_sku(self, sku: str) -> bool: ...


class StockReservationRepository(ABC):
    @abstractmethod
    def reserve(self, order_id: str, quantities: dict[str, int]) -> ReservationOutcome:
        """Reserves every quantity or none, in one transaction, and records
        the order's hold. A second call for the same order is a no-op that
        reports the existing hold."""

    @abstractmethod
    def release(self, order_id: str) -> ReservationOutcome:
        """Returns a RESERVED hold's quantities to stock. With no hold yet,
        records a RELEASED tombstone so a later reserve is skipped."""


class CategoryRepository(ABC):
    @abstractmethod
    def save(self, category: Category) -> None: ...

    @abstractmethod
    def find_by_id(self, category_id: str) -> Category | None: ...

    @abstractmethod
    def find_children(self, parent_id: str | None) -> list[Category]: ...
