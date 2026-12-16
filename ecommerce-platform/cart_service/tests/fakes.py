from __future__ import annotations

import copy
import threading
from datetime import datetime

from app.domain.enums import CartStatus
from app.domain.exceptions import ConcurrentCartUpdateError
from app.domain.models import Cart
from app.repository.interfaces import CartRepository


class InMemoryCartRepository(CartRepository):
    """Same contract as MongoCartRepository: copies in and out, and a save
    succeeds only if the stored version is the one that was read."""

    def __init__(self):
        self._lock = threading.Lock()
        self._carts: dict[str, Cart] = {}

    def save(self, cart: Cart) -> None:
        with self._lock:
            stored = self._carts.get(cart.user_id)
            if (stored.version if stored else 0) != cart.version or (stored and stored.id != cart.id):
                raise ConcurrentCartUpdateError(cart.user_id)
            cart.version += 1
            self._carts[cart.user_id] = copy.deepcopy(cart)

    def find_by_user_id(self, user_id: str) -> Cart | None:
        with self._lock:
            cart = self._carts.get(user_id)
            return copy.deepcopy(cart) if cart else None

    def delete(self, user_id: str) -> None:
        self._carts.pop(user_id, None)

    def find_user_ids_with_product(self, product_id: str) -> list[str]:
        return [c.user_id for c in self._carts.values()
                if c.status in (CartStatus.ACTIVE, CartStatus.ABANDONED) and c.quantity_of(product_id)]

    def mark_abandoned(self, untouched_since: datetime) -> list[str]:
        with self._lock:
            ids = [c.user_id for c in self._carts.values()
                   if c.status == CartStatus.ACTIVE and c.items and c.updated_at < untouched_since]
            for user_id in ids:
                self._carts[user_id].status = CartStatus.ABANDONED
                self._carts[user_id].version += 1
            return ids
