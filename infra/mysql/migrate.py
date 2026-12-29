"""Applies versioned SQL migrations to each service's MySQL database.

Each service owns `migrations/NNNN_description.sql` in its own folder. For
every database this runner creates the database if missing, records applied
versions in `schema_migrations`, and applies pending files in version order.
A file that was already applied must not change: its SHA-256 is stored and
a mismatch aborts the run, because an edited migration would leave existing
databases and fresh ones with different schemas.

MySQL commits DDL implicitly, so a file is not atomic. Migrations are kept
to one logical change each and written so that re-running a partially
applied file is safe (IF NOT EXISTS, or guarded ALTERs).

Usage: python migrate.py [--root PATH] [database ...]
Environment: DB_HOST, DB_PORT, DB_USER, DB_PASSWORD.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import sys
import time
from pathlib import Path

import mysql.connector

DATABASES = {
    "user_management_db": "user_management_service",
    "product_catalog_db": "product_catalog_service",
    "order_service_db": "order_service",
    "payment_service_db": "payment_service",
    "notification_service_db": "notification_service",
}
FILE_PATTERN = re.compile(r"^(\d{4})_[a-z0-9_]+\.sql$")


def split_statements(sql: str) -> list[str]:
    """Splits on semicolons that end a line. The migrations contain no
    stored programs, so no statement has an inner line-ending semicolon."""
    lines = [line for line in sql.splitlines() if not line.strip().startswith("--")]
    statements, current = [], []
    for line in lines:
        current.append(line)
        if line.rstrip().endswith(";"):
            statement = "\n".join(current).strip().rstrip(";").strip()
            if statement:
                statements.append(statement)
            current = []
    if "\n".join(current).strip():
        raise ValueError("migration ends with a statement that is not terminated by ';'")
    return statements


def connect(database: str | None = None, attempts: int = 30):
    for attempt in range(1, attempts + 1):
        try:
            return mysql.connector.connect(
                host=os.getenv("DB_HOST", "localhost"),
                port=int(os.getenv("DB_PORT", "3306")),
                user=os.getenv("DB_USER", "root"),
                password=os.getenv("DB_PASSWORD", ""),
                database=database,
                autocommit=True,
            )
        except mysql.connector.Error:
            if attempt == attempts:
                raise
            time.sleep(2)
    raise RuntimeError("unreachable")


def migrate(database: str, folder: Path) -> int:
    files = sorted(p for p in folder.glob("*.sql") if FILE_PATTERN.match(p.name))
    names = [p.name for p in folder.glob("*.sql")]
    bad = [n for n in names if not FILE_PATTERN.match(n)]
    if bad:
        raise SystemExit(f"{database}: unrecognised migration file names {bad}")

    server = connect()
    cursor = server.cursor()
    cursor.execute(f"CREATE DATABASE IF NOT EXISTS `{database}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
    server.close()

    conn = connect(database)
    cursor = conn.cursor()
    cursor.execute(
        """CREATE TABLE IF NOT EXISTS schema_migrations (
               version     CHAR(4)      NOT NULL PRIMARY KEY,
               name        VARCHAR(255) NOT NULL,
               checksum    CHAR(64)     NOT NULL,
               applied_at  DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP
           ) ENGINE = InnoDB"""
    )
    cursor.execute("SELECT version, name, checksum FROM schema_migrations")
    applied = {version: (name, checksum) for version, name, checksum in cursor.fetchall()}

    count = 0
    for path in files:
        version = path.name[:4]
        body = path.read_bytes().replace(b"\r\n", b"\n")
        checksum = hashlib.sha256(body).hexdigest()
        if version in applied:
            if applied[version][1] != checksum:
                raise SystemExit(f"{database}: applied migration {path.name} has been modified")
            continue
        for statement in split_statements(body.decode("utf-8")):
            cursor.execute(statement)
        cursor.execute(
            "INSERT INTO schema_migrations (version, name, checksum) VALUES (%s, %s, %s)",
            (version, path.name, checksum),
        )
        print(f"{database}: applied {path.name}")
        count += 1
    conn.close()
    print(f"{database}: up to date ({len(files)} migrations, {count} applied now)")
    return count


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", help="folder containing the service folders (default: repo ecommerce-platform/)")
    parser.add_argument("databases", nargs="*")
    args = parser.parse_args()
    selected = args.databases or list(DATABASES)
    unknown = set(selected) - set(DATABASES)
    if unknown:
        sys.exit(f"unknown databases {sorted(unknown)}")
    root = Path(args.root) if args.root else Path(__file__).resolve().parents[2] / "ecommerce-platform"
    for database in selected:
        migrate(database, root / DATABASES[database] / "migrations")


if __name__ == "__main__":
    main()
