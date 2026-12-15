"""
Adapter pattern: isolates Order Service's domain from Cart Service's wire
format, same role as product_catalog_client.py plays for Product Catalog.
"""
from __future__ import annotations

import os
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import jwt

from app.api.security import DEV_INTERNAL_JWT_SECRET, INTERNAL_TOKEN_ISSUER

from app.domain.exceptions import CartServiceUnreachableError


@dataclass
class CartItemSnapshot:
    product_id: str
    quantity: int


@dataclass
class CartSnapshot:
    user_id: str
    items: list[CartItemSnapshot]


class CartServiceClient(ABC):
    @abstractmethod
    def get_cart(self, user_id: str) -> CartSnapshot: ...

    @abstractmethod
    def checkout(self, user_id: str) -> None: ...


class HttpCartServiceClient(CartServiceClient):
    def __init__(self, base_url: str | None = None, timeout_seconds: float = 3.0):
        import httpx

        self._base_url = base_url or os.getenv("CART_SERVICE_URL", "http://cart-service:8003")
        self._timeout = timeout_seconds
        self._http = httpx

    @staticmethod
    def _service_headers() -> dict[str, str]:
        """Cart accepts checkout, and another user's cart read, only from an
        internal service token. It is short-lived and signed with a secret
        that is never given to clients, and these calls never pass through
        the gateway."""
        now = datetime.now(timezone.utc)
        token = jwt.encode(
            {
                "iss": INTERNAL_TOKEN_ISSUER,
                "sub": "order-service",
                "role": "SERVICE",
                "iat": now,
                "exp": now + timedelta(seconds=60),
            },
            os.getenv("INTERNAL_JWT_SECRET", DEV_INTERNAL_JWT_SECRET),
            algorithm="HS256",
        )
        return {"Authorization": f"Bearer {token}"}

    def get_cart(self, user_id: str) -> CartSnapshot:
        try:
            response = self._http.get(
                f"{self._base_url}/api/v1/carts/{user_id}", headers=self._service_headers(), timeout=self._timeout
            )
            if response.status_code == 404:
                # No cart document yet: the user has never added anything.
                return CartSnapshot(user_id=user_id, items=[])
            response.raise_for_status()
        except self._http.HTTPError as exc:
            raise CartServiceUnreachableError(user_id) from exc

        body = response.json()
        items = [CartItemSnapshot(product_id=i["product_id"], quantity=i["quantity"]) for i in body["items"]]
        return CartSnapshot(user_id=user_id, items=items)

    def checkout(self, user_id: str) -> None:
        try:
            response = self._http.post(
                f"{self._base_url}/api/v1/carts/{user_id}/checkout",
                headers=self._service_headers(),
                timeout=self._timeout,
            )
            response.raise_for_status()
        except self._http.HTTPError as exc:
            raise CartServiceUnreachableError(user_id) from exc


class InMemoryCartServiceClient(CartServiceClient):
    def __init__(self, carts: dict[str, CartSnapshot] | None = None):
        self._carts = carts or {}
        self.checked_out: list[str] = []

    def register(self, snapshot: CartSnapshot) -> None:
        self._carts[snapshot.user_id] = snapshot

    def get_cart(self, user_id: str) -> CartSnapshot:
        return self._carts.get(user_id, CartSnapshot(user_id=user_id, items=[]))

    def checkout(self, user_id: str) -> None:
        self.checked_out.append(user_id)
