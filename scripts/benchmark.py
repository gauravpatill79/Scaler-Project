"""Times three read paths with and without the optimisation they rely on.

Uses the services' own queries and migrations against the compose stack, in
databases and indexes created for the run and dropped at the end. Timings are
single-client and measured from the host, so compare the columns with each
other rather than with production figures.

Usage: python scripts/benchmark.py [--json PATH]
"""
from __future__ import annotations

import json
import os
import random
import sys
import time
import uuid
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SERVICES = ROOT / "ecommerce-platform"
SUFFIX = uuid.uuid4().hex[:8]
ORDERS = 256_000
PRODUCTS = 50_000
CARTS = 5_000

os.environ.setdefault("DB_HOST", "127.0.0.1")
os.environ.setdefault("DB_PASSWORD", "rootpass")
os.environ.setdefault("MONGO_URI", "mongodb://127.0.0.1:27017")
os.environ.setdefault("REDIS_HOST", "127.0.0.1")
os.environ["MONGO_DB_NAME"] = f"bench_cart_{SUFFIX}"
sys.path[:0] = [str(ROOT / "infra" / "mysql"), str(SERVICES / "cart_service")]

import migrate  # noqa: E402

HISTORY = "SELECT * FROM orders WHERE user_id = %s ORDER BY created_at DESC LIMIT 50 OFFSET 0"
EXPIRY = """SELECT * FROM orders WHERE status = 'PENDING_PAYMENT' AND created_at < %s
            ORDER BY created_at LIMIT 100"""


def timed(call, rounds: int) -> dict:
    call()
    samples = []
    for _ in range(rounds):
        started = time.perf_counter()
        call()
        samples.append((time.perf_counter() - started) * 1000)
    samples.sort()
    return {"p50_ms": round(samples[len(samples) // 2], 2),
            "p95_ms": round(samples[int(len(samples) * 0.95) - 1], 2), "rounds": rounds}


def fetch(cursor, query, params):
    cursor.execute(query, params)
    return cursor.fetchall()


def bench_orders() -> dict:
    database = f"bench_order_{SUFFIX}"
    migrate.migrate(database, SERVICES / "order_service" / "migrations")
    connection = migrate.connect(database)
    cursor = connection.cursor()
    try:
        columns = """(id, user_id, status, total_amount, payment_method, address_line1, address_city,
                      address_state, address_postal_code, address_country, created_at)"""
        row = """UUID(), CONCAT('user-', FLOOR(RAND() * 5000)),
                 IF(RAND() < 0.01, 'PENDING_PAYMENT', 'DELIVERED'), 499.00, 'CARD', '1 Test Street',
                 'Pune', 'MH', '411001', 'IN', UTC_TIMESTAMP() - INTERVAL FLOOR(RAND() * 525600) MINUTE"""
        for _ in range(1000):
            cursor.execute(f"INSERT INTO orders {columns} SELECT {row}")
        while True:
            cursor.execute("SELECT COUNT(*) FROM orders")
            if cursor.fetchone()[0] >= ORDERS:
                break
            cursor.execute(f"INSERT INTO orders {columns} SELECT {row} FROM orders")
        cursor.execute("ANALYZE TABLE orders")
        cursor.fetchall()

        def history():
            return fetch(cursor, HISTORY, (f"user-{random.randrange(5000)}",))

        cursor.execute("SELECT UTC_TIMESTAMP() - INTERVAL 30 MINUTE")
        cutoff = cursor.fetchone()[0]

        def expiry():
            return fetch(cursor, EXPIRY, (cutoff,))

        after = {"history": timed(history, 200), "expiry": timed(expiry, 200)}
        cursor.execute("""ALTER TABLE orders DROP INDEX idx_order_user, DROP INDEX uq_order_idempotency,
                          DROP INDEX idx_order_status, DROP INDEX idx_order_status_created""")
        before = {"history": timed(history, 20), "expiry": timed(expiry, 20)}
    finally:
        cursor.execute(f"DROP DATABASE `{database}`")
        connection.close()
    return {name: {"rows": ORDERS, "before": before[name], "after": after[name]} for name in after}


def bench_search() -> dict:
    from elasticsearch import Elasticsearch, helpers

    database, index = f"bench_catalog_{SUFFIX}", f"bench-products-{SUFFIX}"
    migrate.migrate(database, SERVICES / "product_catalog_service" / "migrations")
    connection = migrate.connect(database)
    cursor = connection.cursor()
    client = Elasticsearch(os.getenv("ELASTICSEARCH_URL", "http://127.0.0.1:9200"))
    try:
        random.seed(5)
        brands = ["Nova", "Orbit", "Zenith", "Pulse", "Vertex", "Quanta", "Lumen", "Atlas"]
        kinds = ["Smartphone", "Headphones", "Laptop", "Charger", "Backpack", "Keyboard", "Monitor", "Camera"]
        category = str(uuid.uuid4())
        cursor.execute("INSERT INTO categories (id, name, slug) VALUES (%s, 'Bench', 'bench')", (category,))
        rows = []
        for n in range(PRODUCTS):
            name = f"{random.choice(brands)} {random.choice(kinds)} {n}"
            rows.append((str(uuid.uuid4()), f"B-{n}", name, f"{name} with a one year warranty", category))
        for start in range(0, PRODUCTS, 5000):
            cursor.executemany(
                """INSERT INTO products (id, sku, name, description, price, category_id, status, stock_quantity)
                   VALUES (%s, %s, %s, %s, 10.00, %s, 'ACTIVE', 5)""", rows[start:start + 5000])
        client.indices.create(index=index, mappings={"properties": {
            "name": {"type": "text"}, "description": {"type": "text"}, "status": {"type": "keyword"}}})
        helpers.bulk(client, ({"_index": index, "_id": r[0], "name": r[2], "description": r[3], "status": "ACTIVE"}
                              for r in rows), refresh=True)

        def like(term):
            pattern = f"%{term}%"
            return fetch(cursor, """SELECT * FROM products WHERE status = 'ACTIVE'
                                    AND (name LIKE %s OR description LIKE %s)
                                    ORDER BY name LIMIT 20""", (pattern, pattern))

        def match(term):
            return client.search(index=index, size=20, query={"bool": {
                "must": [{"multi_match": {"query": term, "fields": ["name^3", "description"], "fuzziness": "AUTO"}}],
                "filter": [{"term": {"status": "ACTIVE"}}]}})["hits"]["hits"]

        return {"search": {"rows": PRODUCTS, "before": timed(lambda: like(random.choice(kinds)), 40),
                           "after": timed(lambda: match(random.choice(kinds)), 200),
                           "typo_hits_before": len(like("Smartphnoe")), "typo_hits_after": len(match("Smartphnoe"))}}
    finally:
        client.options(ignore_status=404).indices.delete(index=index)
        cursor.execute(f"DROP DATABASE `{database}`")
        connection.close()


def bench_cart() -> dict:
    from app.domain.models import Cart
    from app.infrastructure.cache.redis_cache import RedisCartCache
    from app.infrastructure.db.database import Database
    from app.repository.mongo_repository import MongoCartRepository

    database = Database.instance()
    database.ensure_indexes()
    repository, cache = MongoCartRepository(), RedisCartCache(ttl_seconds=300)
    users = [f"bench-{SUFFIX}-{n}" for n in range(CARTS)]
    try:
        for user in users:
            cart = Cart(user_id=user)
            for line in range(5):
                cart.add_item(f"product-{line}", f"Product {line}", Decimal("199.00"), 2)
            repository.save(cart)
            cache.set(cart)
        return {"cart": {"rows": CARTS,
                         "before": timed(lambda: repository.find_by_user_id(random.choice(users)), 3000),
                         "after": timed(lambda: cache.get(random.choice(users)), 3000)}}
    finally:
        for user in users:
            cache.invalidate(user)
        database._client.drop_database(os.environ["MONGO_DB_NAME"])


def main() -> None:
    measured = {**bench_orders(), **bench_search(), **bench_cart()}
    labels = {"history": "Order history, indexed by user", "expiry": "Unpaid-order scan, indexed by status and age",
              "search": "Product search, Elasticsearch instead of LIKE", "cart": "Cart read, Redis instead of MongoDB"}
    print(f"\n{'':48}{'rows':>9}{'before p50':>12}{'after p50':>11}{'before p95':>12}{'after p95':>11}")
    for name, label in labels.items():
        m = measured[name]
        print(f"{label:48}{m['rows']:>9}{m['before']['p50_ms']:>12}{m['after']['p50_ms']:>11}"
              f"{m['before']['p95_ms']:>12}{m['after']['p95_ms']:>11}")
    print(f"Hits for the misspelling 'Smartphnoe': LIKE {measured['search']['typo_hits_before']}, "
          f"Elasticsearch {measured['search']['typo_hits_after']}")
    if "--json" in sys.argv:
        Path(sys.argv[sys.argv.index("--json") + 1]).write_text(json.dumps(measured, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
