"""
Singleton pattern: exactly one connection pool per process. Every repository
pulls connections from here instead of opening its own — cheap to test
(swap out `Database._instance`) and cheap on the DB (bounded pool size).
"""
from __future__ import annotations

import os
import threading
from contextlib import contextmanager
from typing import Iterator

import mysql.connector
from mysql.connector.errors import PoolError
from mysql.connector.pooling import MySQLConnectionPool


class Database:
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
            pool_name="user_mgmt_pool",
            pool_size=size,
            host=os.getenv("DB_HOST", "localhost"),
            port=int(os.getenv("DB_PORT", "3306")),
            user=os.getenv("DB_USER", "root"),
            password=os.getenv("DB_PASSWORD", ""),
            database=os.getenv("DB_NAME", "user_management_db"),
            autocommit=False,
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
            self._available.release()  # returns the connection to the pool

    def ping(self) -> None:
        with self.connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT 1")
            cursor.fetchall()
            cursor.close()
