from __future__ import annotations

import os
from contextlib import contextmanager
from typing import Iterator

import mysql.connector
from mysql.connector.constants import ClientFlag
from mysql.connector.pooling import MySQLConnectionPool


class Database:
    """Singleton — one pooled connection source per process (see
    user_management_service for the identical rationale)."""

    _instance: "Database | None" = None

    def __init__(self, pool_size: int = 10):
        self._pool = MySQLConnectionPool(
            pool_name="product_catalog_pool",
            pool_size=pool_size,
            host=os.getenv("DB_HOST", "localhost"),
            port=int(os.getenv("DB_PORT", "3306")),
            user=os.getenv("DB_USER", "root"),
            password=os.getenv("DB_PASSWORD", ""),
            database=os.getenv("DB_NAME", "product_catalog_db"),
            autocommit=False,
            # rowcount reports matched rather than changed rows, so an update
            # that leaves a value unchanged (same price again) is not
            # mistaken for a missing product.
            client_flags=[ClientFlag.FOUND_ROWS],
        )

    @classmethod
    def instance(cls) -> "Database":
        if cls._instance is None:
            cls._instance = Database()
        return cls._instance

    @contextmanager
    def connection(self) -> Iterator[mysql.connector.MySQLConnection]:
        conn = self._pool.get_connection()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def ping(self) -> None:
        with self.connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT 1")
            cursor.fetchall()
            cursor.close()
