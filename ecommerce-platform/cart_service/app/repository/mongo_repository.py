from __future__ import annotations

from datetime import datetime, timezone

from bson.decimal128 import Decimal128
from pymongo.errors import DuplicateKeyError

from app.domain.enums import CartStatus
from app.domain.exceptions import ConcurrentCartUpdateError
from app.domain.models import Cart, CartItem
from app.infrastructure.db.database import Database
from app.repository.interfaces import CartRepository


def _item_to_document(item: CartItem) -> dict:
    return {
        "product_id": item.product_id,
        "name_snapshot": item.name_snapshot,
        "price_snapshot": Decimal128(item.price_snapshot),
        "quantity": item.quantity,
        "added_at": item.added_at,
        "unavailable_reason": item.unavailable_reason,
    }


def _document_to_item(doc: dict) -> CartItem:
    return CartItem(
        product_id=doc["product_id"],
        name_snapshot=doc["name_snapshot"],
        price_snapshot=doc["price_snapshot"].to_decimal(),
        quantity=doc["quantity"],
        added_at=doc["added_at"],
        unavailable_reason=doc.get("unavailable_reason"),
    )


def _cart_to_document(cart: Cart, version: int) -> dict:
    return {
        "_id": cart.id,
        "user_id": cart.user_id,
        "items": [_item_to_document(i) for i in cart.items],
        "status": cart.status.value,
        "version": version,
        "created_at": cart.created_at,
        "updated_at": cart.updated_at,
    }


def _document_to_cart(doc: dict) -> Cart:
    return Cart(
        id=doc["_id"],
        user_id=doc["user_id"],
        items=[_document_to_item(i) for i in doc["items"]],
        status=CartStatus(doc["status"]),
        version=doc.get("version", 0),
        created_at=doc["created_at"],
        updated_at=doc["updated_at"],
    )


class MongoCartRepository(CartRepository):
    def __init__(self, db: Database | None = None):
        self._db = db or Database.instance()

    def save(self, cart: Cart) -> None:
        """Replaces the document only if its version is still the one read
        (documents written before versioning have none). A whole-document
        replace without this check lost concurrent changes to the cart. A
        concurrent first write for the same user fails on the unique user_id
        index instead of creating a second cart."""
        expected = {"_id": cart.id, "version": cart.version} if cart.version else {
            "_id": cart.id, "version": {"$exists": False}}
        try:
            self._db.carts.replace_one(expected, _cart_to_document(cart, cart.version + 1), upsert=True)
        except DuplicateKeyError as exc:
            raise ConcurrentCartUpdateError(cart.user_id) from exc
        cart.version += 1

    def find_by_user_id(self, user_id: str) -> Cart | None:
        doc = self._db.carts.find_one({"user_id": user_id})
        return _document_to_cart(doc) if doc else None

    def delete(self, user_id: str) -> None:
        self._db.carts.delete_one({"user_id": user_id})

    def find_user_ids_with_product(self, product_id: str) -> list[str]:
        cursor = self._db.carts.find(
            {"items.product_id": product_id, "status": {"$in": [CartStatus.ACTIVE.value, CartStatus.ABANDONED.value]}},
            {"user_id": 1},
        )
        return [doc["user_id"] for doc in cursor]

    def mark_abandoned(self, untouched_since: datetime) -> list[str]:
        # Stored datetimes are naive UTC (pymongo default), so the cutoff is too.
        cutoff = untouched_since.astimezone(timezone.utc).replace(tzinfo=None)
        query = {"status": CartStatus.ACTIVE.value, "updated_at": {"$lt": cutoff}, "items.0": {"$exists": True}}
        user_ids = [doc["user_id"] for doc in self._db.carts.find(query, {"user_id": 1})]
        if user_ids:
            self._db.carts.update_many(
                {**query, "user_id": {"$in": user_ids}},
                {"$set": {"status": CartStatus.ABANDONED.value}, "$inc": {"version": 1}},
            )
        return user_ids
