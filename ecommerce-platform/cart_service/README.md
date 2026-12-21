# Cart Service

Shopping carts: PRD 3.1, 3.2 and the cart side of 3.3. MongoDB is the system of record (one document per user), with Redis as a cache-aside layer (`cart:{user_id}`, 30 minutes).

## Layers

```
app/
  domain/          entities, enums, exceptions (no framework imports)
  repository/      interfaces + mongo_repository.py (MongoDB `cart_service_db`)
  infrastructure/  db/ (MongoDB, index creation), cache/ (Redis), clients/ (Product Catalog over HTTP), messaging/ (publisher, consume loop, catalog consumer)
  services/        use cases
  api/             routes, DTOs, dependencies.py (composition root), security.py (token checks)
  main.py          FastAPI app, /health, /ready; consumer.py (catalog-sync worker)
migrations/        none (MongoDB; indexes created at startup)
tests/             unit/, contract/, integration/ (marked `integration`)
```

## Endpoints

| Method and path | Access | Purpose |
|---|---|---|
| `GET /api/v1/carts/{user_id}` | owner, or internal service token | Lines with price, quantity, line total and availability; subtotal |
| `POST /api/v1/carts/{user_id}/items` | owner | Add (quantity checked against stock) |
| `PATCH`, `DELETE /api/v1/carts/{user_id}/items/{product_id}` | owner | Change quantity; remove |
| `DELETE /api/v1/carts/{user_id}` | owner | Clear |
| `POST /api/v1/carts/{user_id}/checkout` | internal service token only; not routed by the gateway | Called by Order after saving the order; empties the cart |

## Events

**Published:**
- `cart.item_added`
- `cart.item_removed`
- `cart.item_quantity_updated`
- `cart.cleared`
- `cart.checked_out`

**Consumed by the worker:**
- `product.price_changed`: line prices follow the catalog.
- `product.discontinued` and `product.stock_changed`: lines are flagged with `unavailable_reason`.

## Behaviour worth knowing

- **Optimistic concurrency.** Every document has a `version`; a save matches the version that was read, and a conflicting change is applied again to fresh data. A concurrent first write for the same user fails on the unique `user_id` index.
- **Checkout.** Checkout empties the cart, so items are never ordered twice. The next add reopens it as ACTIVE.
- **Abandoned carts.** The worker marks ACTIVE, non-empty carts untouched for `CART_ABANDON_AFTER_DAYS` as ABANDONED; they reopen with their items on the next add.
- **Cache failures.** Cache errors never fail a request; MongoDB is authoritative.

## Patterns

- **Aggregate root:** `Cart`.
- **Cache-aside:** Redis.
- **Adapter:** the catalog client.
- **Repository.**
- **Observer:** Kafka.

## Configuration

`MONGO_URI`, `MONGO_DB_NAME`, `REDIS_HOST`, `REDIS_PORT`, `PRODUCT_CATALOG_SERVICE_URL`, `CART_ABANDON_AFTER_DAYS`, `KAFKA_BOOTSTRAP_SERVERS`, `JWT_SECRET`, `INTERNAL_JWT_SECRET`.

## Run and test

The service runs inside the compose stack (`docker compose up --build -d --wait` at the repository root) and is reached through the gateway at `http://localhost:8000`.

To run its tests in isolation (each service needs its own process, because every service's package is `app`):

```powershell
cd ecommerce-platform\cart_service
..\..\.venv\Scripts\python.exe -m pytest -q                 # unit + contract
..\..\.venv\Scripts\python.exe -m pytest -q -m integration  # needs the stack
```

`.\scripts\test.ps1` at the repository root creates `.venv` and runs every service.
