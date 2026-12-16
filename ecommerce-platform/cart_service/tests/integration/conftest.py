"""A throwaway MongoDB database on the compose MongoDB (MONGO_URI, default
mongodb://localhost:27017), with the service's indexes, dropped afterwards."""
from __future__ import annotations

import os
import uuid

import pytest


@pytest.fixture(scope="session")
def mongo_database():
    os.environ.setdefault("MONGO_URI", "mongodb://localhost:27017")
    os.environ["MONGO_DB_NAME"] = f"cart_it_{uuid.uuid4().hex[:10]}"

    from app.infrastructure.db.database import Database

    Database._instance = None
    db = Database.instance()
    db.ensure_indexes()
    yield db
    db._client.drop_database(os.environ["MONGO_DB_NAME"])
    Database._instance = None
