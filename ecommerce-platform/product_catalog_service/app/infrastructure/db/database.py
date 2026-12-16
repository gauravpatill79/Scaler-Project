from __future__ import annotations

import os
import threading
from contextlib import contextmanager
from typing import Iterator

import mysql.connector
from mysql.connector.constants import ClientFlag
from mysql.connector.errors import PoolError
from mysql.connector.pooling import MySQLConnectionPool


class Database:
    """Singleton — one pooled connection source per process (see
    user_management_service for the identical rationale)."""

    _instance: "Database | None" = None

    def __init__(self, pool_size: int | None = None):
        size = pool_size or int(os.getenv("DB_POOL_SIZE", "20"))
        # mysql-connector's pool raises at once when every connection is in
        # use, while FastAPI serves sync routes on up to 40 threads. The
        # semaphore makes callers queue for a free connection instead, up
        # to DB_POOL_TIMEOUT_SECONDS, and only then fail.
        self._available = threading.BoundedSemaphore(size)
        self._wait_seconds = float(os.getenv("DB_POOL_TIMEOUT_SECONDS", "5"))
        self._pool = MySQLConnectionPool(
            pool_name="product_catalog_pool",
            pool_size=size,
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
        if not self._available.acquire(timeout=self._wait_seconds):
            raise PoolError(f"No database connection became free within {self._wait_seconds}s")
        try:
            conn = self._pool.get_connection()
        except Exception:
            self._available.release()
            raise
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()  # returns the connection to the pool
            self._available.release()

    def ping(self) -> None:
        with self.connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT 1")
            cursor.fetchall()
            cursor.close()
