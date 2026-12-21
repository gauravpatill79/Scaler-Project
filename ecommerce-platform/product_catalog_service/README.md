# Product Catalog Service

Categories, products, search and stock: PRD 2.1–2.3, and the stock side of checkout. MySQL is the source of truth; Elasticsearch is a derived search index.

## Layers

```
app/
  domain/          entities, enums, exceptions (no framework imports)
  repository/      interfaces + mysql_repository.py (MySQL `product_catalog_db`)
  infrastructure/  db/, messaging/ (publisher, consume loop, stock consumer), search/ (Elasticsearch adapter with explicit mapping)
  services/        use cases
  api/             routes, DTOs, dependencies.py (composition root), security.py (token checks)
  main.py          FastAPI app, /health, /ready; consumer.py (stock worker)
migrations/        versioned SQL applied by infra/mysql/migrate.py
tests/             unit/, contract/, integration/ (marked `integration`)
```

## Endpoints

| Method and path | Access | Purpose |
|---|---|---|
| `GET /api/v1/products/{id}` | public | Details with images and specifications |
| `GET /api/v1/categories/tree` | public | Category tree |
| `GET /api/v1/categories/{id}/products` | public | Products in a category |
| `GET /api/v1/search?q=&category_id=` | public | Fuzzy keyword search over active products |
| `POST /api/v1/products`, `POST /api/v1/categories` | admin | Create |
| `PATCH /api/v1/products/{id}/price`, `PATCH .../stock` | admin | Price; stock delta (never below zero) |
| `POST /api/v1/products/{id}/publish`, `.../discontinue` | admin | Status |

## Events

**Published:**
- `product.created`
- `product.updated`
- `product.price_changed`
- `product.stock_changed` (carries `order_id` when caused by an order)
- `product.discontinued`
- `stock.reservation_failed`

**Consumed by the stock worker:**
- `order.created`: reserves every item or none.
- `order.cancelled`, `order.payment_failed`: release the held stock.

## Behaviour worth knowing

- **Atomic stock and price changes.** Stock, price, publish and discontinue are single conditional SQL statements. A whole-row save of a product read earlier would overwrite a concurrent reservation.
- **Reservation.**
  - One conditional `UPDATE ... WHERE status = 'ACTIVE' AND stock_quantity >= q` per product, in ascending product-id order, so multi-item orders cannot deadlock each other.
  - A per-order row in `stock_order_holds` (RESERVED, RELEASED or FAILED) makes redelivery a no-op.
  - A release that arrives before its reservation leaves a RELEASED tombstone, so the late reservation is skipped.
- **Search index.** The `products` index is created at startup with an explicit mapping: `keyword` for exact filters, `text` for name and description, and a dynamic template for specification values. Indexing after a database commit is best-effort.
- **Connection pool.** The pool uses `FOUND_ROWS`, so an update that rewrites the current value is not mistaken for "not found".

## Patterns

- **Builder:** `ProductBuilder`.
- **Adapter:** Elasticsearch.
- **Repository.**
- **Composite read:** the category tree.
- **Observer:** Kafka.

## Configuration

`ELASTICSEARCH_URL`, `DB_*`, `DB_POOL_SIZE`, `KAFKA_BOOTSTRAP_SERVERS`, `JWT_SECRET`.

## Run and test

The service runs inside the compose stack (`docker compose up --build -d --wait` at the repository root) and is reached through the gateway at `http://localhost:8000`.

To run its tests in isolation (each service needs its own process, because every service's package is `app`):

```powershell
cd ecommerce-platform\product_catalog_service
..\..\.venv\Scripts\python.exe -m pytest -q                 # unit + contract
..\..\.venv\Scripts\python.exe -m pytest -q -m integration  # needs the stack
```

`.\scripts\test.ps1` at the repository root creates `.venv` and runs every service.
