from __future__ import annotations

import copy

from app.domain.models import Cart
from app.repository.interfaces import CartRepository


class InMemoryCartRepository(CartRepository):
    """Stores deep copies so tests observe only what was explicitly saved,
    matching the document store's behaviour."""

    def __init__(self):
        self._carts: dict[str, Cart] = {}

    def save(self, cart: Cart) -> None:
        self._carts[cart.user_id] = copy.deepcopy(cart)

    def find_by_user_id(self, user_id: str) -> Cart | None:
        cart = self._carts.get(user_id)
        return copy.deepcopy(cart) if cart else None

    def delete(self, user_id: str) -> None:
        self._carts.pop(user_id, None)
