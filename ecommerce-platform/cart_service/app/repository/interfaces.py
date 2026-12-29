from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime

from app.domain.models import Cart


class CartRepository(ABC):
    @abstractmethod
    def save(self, cart: Cart) -> None: ...

    @abstractmethod
    def find_by_user_id(self, user_id: str) -> Cart | None: ...

    @abstractmethod
    def delete(self, user_id: str) -> None: ...

    @abstractmethod
    def find_user_ids_with_product(self, product_id: str) -> list[str]:
        """Users whose ACTIVE or ABANDONED cart contains the product."""

    @abstractmethod
    def mark_abandoned(self, untouched_since: datetime) -> list[str]:
        """Marks non-empty ACTIVE carts not updated since the cutoff as
        ABANDONED; returns the affected user ids."""
