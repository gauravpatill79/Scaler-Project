"""
MongoDB is the system of record for a cart. Redis is a cache-aside layer in
front of it (3.2's "quickly retrieve a user's cart" requirement). Every
mutation writes to Mongo first; if that succeeds, the cache is refreshed and
a Kafka event is published, both wrapped so a Redis or Kafka outage cannot
fail a request that already has a durable, correct Mongo document — the
same best-effort pattern used in Product Catalog Service.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Callable, TypeVar

from app.domain.enums import CartEventType
from app.domain.exceptions import (
    CartNotFoundError,
    ConcurrentCartUpdateError,
    ItemNotInCartError,
    ProductUnavailableError,
)
from app.domain.models import Cart
from app.infrastructure.cache.redis_cache import CartCache
from app.infrastructure.clients.product_catalog_client import ProductCatalogClient, ProductSnapshot
from app.infrastructure.messaging.event_publisher import CartEvent, EventPublisher
from app.repository.interfaces import CartRepository

logger = logging.getLogger(__name__)

T = TypeVar("T")
MAX_SAVE_ATTEMPTS = 5


class CartService:
    def __init__(
        self,
        repo: CartRepository,
        cache: CartCache,
        product_client: ProductCatalogClient,
        publisher: EventPublisher,
        abandon_after_days: int | None = None,
    ):
        self._repo = repo
        self._cache = cache
        self._product_client = product_client
        self._publisher = publisher
        self._abandon_after = timedelta(
            days=abandon_after_days
            if abandon_after_days is not None
            else int(os.getenv("CART_ABANDON_AFTER_DAYS", "7"))
        )

    def _safe_cache_set(self, cart: Cart) -> None:
        try:
            self._cache.set(cart)
        except Exception:
            logger.exception("Failed to update cart cache for user %s", cart.user_id)

    def _safe_cache_invalidate(self, user_id: str) -> None:
        try:
            self._cache.invalidate(user_id)
        except Exception:
            logger.exception("Failed to invalidate cart cache for user %s", user_id)

    def _safe_publish(self, topic: str, event: CartEvent) -> None:
        try:
            self._publisher.publish(topic, event)
        except Exception:
            logger.exception("Failed to publish %s event for user %s", topic, event.user_id)

    def get_cart(self, user_id: str) -> Cart:
        try:
            cached = self._cache.get(user_id)
            if cached is not None:
                return cached
        except Exception:
            logger.exception("Cart cache read failed for user %s, falling back to Mongo", user_id)

        cart = self._repo.find_by_user_id(user_id)
        if cart is None:
            raise CartNotFoundError(user_id)

        self._safe_cache_set(cart)
        return cart

    def _mutate(self, user_id: str, change: Callable[[Cart], T], create: bool = False) -> tuple[Cart, T]:
        """Reads the cart, applies `change`, and saves it with the version that
        was read. If another request saved in between, the change is applied
        again to the fresh cart instead of overwriting the other update."""
        for _ in range(MAX_SAVE_ATTEMPTS):
            cart = self._repo.find_by_user_id(user_id)
            if cart is None:
                if not create:
                    raise CartNotFoundError(user_id)
                cart = Cart(user_id=user_id)
            result = change(cart)
            try:
                self._repo.save(cart)
            except ConcurrentCartUpdateError:
                continue
            return cart, result
        raise ConcurrentCartUpdateError(user_id)

    @staticmethod
    def _ensure_stock_covers(snapshot: ProductSnapshot, requested: int) -> None:
        # Early rejection only: stock can still change before the order is
        # placed, and the reservation on order.created is the binding check.
        if snapshot.stock_quantity is not None and requested > snapshot.stock_quantity:
            raise ProductUnavailableError(
                snapshot.product_id, f"only {snapshot.stock_quantity} in stock, requested {requested}"
            )

    def add_item(self, user_id: str, product_id: str, quantity: int) -> Cart:
        snapshot = self._product_client.get_product(product_id)
        if not snapshot.is_purchasable:
            raise ProductUnavailableError(product_id, "out of stock or not active")

        def change(cart: Cart) -> None:
            self._ensure_stock_covers(snapshot, cart.quantity_of(product_id) + quantity)
            cart.add_item(product_id, snapshot.name, snapshot.price, quantity)
            cart.apply_availability(product_id, None)

        cart, _ = self._mutate(user_id, change, create=True)
        self._safe_cache_set(cart)
        self._safe_publish(
            CartEventType.ITEM_ADDED.value,
            CartEvent(CartEventType.ITEM_ADDED, user_id, {"product_id": product_id, "quantity": quantity}),
        )
        return cart

    def update_quantity(self, user_id: str, product_id: str, quantity: int) -> Cart:
        snapshot = None

        def change(cart: Cart) -> None:
            nonlocal snapshot
            if cart.quantity_of(product_id) == 0:
                raise ItemNotInCartError(product_id)
            snapshot = snapshot or self._product_client.get_product(product_id)
            self._ensure_stock_covers(snapshot, quantity)
            cart.update_quantity(product_id, quantity)

        cart, _ = self._mutate(user_id, change)
        self._safe_cache_set(cart)
        self._safe_publish(
            CartEventType.ITEM_QUANTITY_UPDATED.value,
            CartEvent(CartEventType.ITEM_QUANTITY_UPDATED, user_id, {"product_id": product_id, "quantity": quantity}),
        )
        return cart

    def remove_item(self, user_id: str, product_id: str) -> Cart:
        cart, _ = self._mutate(user_id, lambda c: c.remove_item(product_id))
        self._safe_cache_set(cart)
        self._safe_publish(
            CartEventType.ITEM_REMOVED.value,
            CartEvent(CartEventType.ITEM_REMOVED, user_id, {"product_id": product_id}),
        )
        return cart

    def clear_cart(self, user_id: str) -> Cart:
        cart, _ = self._mutate(user_id, lambda c: c.clear())
        self._safe_cache_set(cart)
        self._safe_publish(CartEventType.CART_CLEARED.value, CartEvent(CartEventType.CART_CLEARED, user_id, {}))
        return cart

    def mark_checked_out(self, user_id: str) -> Cart:
        """Called by Order Management Service at the start of checkout (3.3)."""

        def change(cart: Cart) -> dict:
            checked_out = {"item_count": cart.item_count(), "subtotal": str(cart.subtotal())}
            cart.mark_checked_out()
            return checked_out

        cart, checked_out = self._mutate(user_id, change)
        self._safe_cache_invalidate(user_id)
        self._safe_publish(
            CartEventType.CART_CHECKED_OUT.value,
            CartEvent(CartEventType.CART_CHECKED_OUT, user_id, checked_out),
        )
        return cart

    # ---- reactions to catalog events and scheduled jobs ----

    def _apply_to_carts_with(self, product_id: str, change: Callable[[Cart], bool]) -> int:
        updated = 0
        for user_id in self._repo.find_user_ids_with_product(product_id):
            try:
                cart, changed = self._mutate(user_id, change)
            except CartNotFoundError:
                continue
            if changed:
                updated += 1
                self._safe_cache_invalidate(user_id)
        return updated

    def apply_price_change(self, product_id: str, new_price: Decimal) -> int:
        """Keeps cart review (3.2) showing the current price; Order still
        re-reads prices from the catalog at checkout."""
        return self._apply_to_carts_with(product_id, lambda c: c.apply_price(product_id, new_price))

    def mark_discontinued(self, product_id: str) -> int:
        return self._apply_to_carts_with(product_id, lambda c: c.apply_availability(product_id, "discontinued"))

    def apply_stock_level(self, product_id: str, available: int) -> int:
        def change(cart: Cart) -> bool:
            wanted = cart.quantity_of(product_id)
            if available >= wanted:
                reason = None
            elif available == 0:
                reason = "out_of_stock"
            else:
                reason = f"only {available} in stock"
            return cart.apply_availability(product_id, reason)

        return self._apply_to_carts_with(product_id, change)

    def mark_abandoned_carts(self) -> str | None:
        cutoff = datetime.now(timezone.utc) - self._abandon_after
        user_ids = self._repo.mark_abandoned(cutoff)
        for user_id in user_ids:
            self._safe_cache_invalidate(user_id)
        return f"marked {len(user_ids)} carts abandoned" if user_ids else None
