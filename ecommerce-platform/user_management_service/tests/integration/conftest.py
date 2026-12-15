"""Integration fixtures: a throwaway database on the compose MySQL, created
with the real migrations and dropped afterwards. Connection settings come
from DB_HOST/DB_PORT/DB_USER/DB_PASSWORD (defaults match docker-compose)."""
from __future__ import annotations

import importlib.util
import os
import uuid
from pathlib import Path

import pytest

SERVICE_ROOT = Path(__file__).resolve().parents[2]
MIGRATE = SERVICE_ROOT.parents[1] / "infra" / "mysql" / "migrate.py"


def _load_migrator():
    spec = importlib.util.spec_from_file_location("migrate", MIGRATE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="session")
def mysql_database():
    os.environ.setdefault("DB_HOST", "127.0.0.1")
    os.environ.setdefault("DB_PASSWORD", "rootpass")
    migrator = _load_migrator()
    name = f"um_it_{uuid.uuid4().hex[:10]}"
    migrator.migrate(name, SERVICE_ROOT / "migrations")
    os.environ["DB_NAME"] = name

    from app.infrastructure.db.database import Database

    Database._instance = None
    yield name
    Database._instance = None
    conn = migrator.connect()
    conn.cursor().execute(f"DROP DATABASE `{name}`")
    conn.close()
