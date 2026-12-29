from __future__ import annotations

import os

from pymongo import MongoClient
from pymongo.collection import Collection


class Database:
    """Singleton — one MongoClient (which itself pools connections
    internally) per process."""

    _instance: "Database | None" = None

    def __init__(self):
        uri = os.getenv("MONGO_URI", "mongodb://localhost:27017")
        db_name = os.getenv("MONGO_DB_NAME", "cart_service_db")
        self._client: MongoClient = MongoClient(uri, serverSelectionTimeoutMS=5000)
        self._db = self._client[db_name]

    @classmethod
    def instance(cls) -> "Database":
        if cls._instance is None:
            cls._instance = Database()
        return cls._instance

    @property
    def carts(self) -> Collection:
        return self._db["carts"]

    def ensure_indexes(self) -> None:
        """Idempotent. mongo_init.js only runs on an empty volume, so indexes
        added later are created here at startup."""
        self.carts.create_index("user_id", unique=True)
        self.carts.create_index([("status", 1), ("updated_at", 1)])
        self.carts.create_index("items.product_id")

    def ping(self) -> None:
        self._client.admin.command("ping")
