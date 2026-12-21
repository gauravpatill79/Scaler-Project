# Order Management Service

Checkout orchestration and the order lifecycle: PRD 3.3 and 4.1–4.3.

## Layers

```
app/
  domain/          entities, enums, exceptions (no framework imports)
  repository/      interfaces + mysql_repository.py (MySQL `order_service_db`)
  infrastructure/  db/, clients/ (Cart with an internal service token, Product Catalog), messaging/ (publisher, consume loop, payment/stock consumer)
  services/        use cases
  api/             routes, DTOs, dependencies.py (composition root), security.py (token checks)
  main.py          FastAPI app, /health, /ready; consumer.py (worker with the unpaid-order expiry job)
migrations/        versioned SQL applied by infra/mysql/migrate.py
tests/             unit/, contract/, integration/ (marked `integration`)
```

## Endpoints

| Method and path | Access | Purpose |
|---|---|---|
| `POST /api/v1/users/{user_id}/orders` | owner | Checkout with `address`, `payment_method` (`CARD`, `NET_BANKING`, `WALLET`, `UPI`) and an optional `Idempotency-Key` header |
| `GET /api/v1/users/{user_id}/orders` | owner or admin | Order history |
| `GET /api/v1/orders/{id}`, `GET /api/v1/orders/{id}/tracking` | owner or admin | Order details; status and tracking number |
| `POST /api/v1/orders/{id}/cancel` | owner or admin | Allowed from PENDING_PAYMENT, PAID or PROCESSING (409 otherwise) |
| `POST /api/v1/orders/{id}/processing`, `/ship`, `/deliver` | admin | Fulfilment |

## Lifecycle

PENDING_PAYMENT → PAID → PROCESSING → SHIPPED → DELIVERED. CANCELLED is reachable from PENDING_PAYMENT, PAID and PROCESSING; PAYMENT_FAILED only from PENDING_PAYMENT.

- **Automatic processing.** A paid order moves to PROCESSING on its own (`ORDER_AUTO_PROCESSING`).
- **Conditional writes.** Every transition is a conditional update on the status that was read, with the history row written in the same transaction.

## Events

**Published:**
- `order.created`, with items, total and payment method
- `order.paid`
- `order.processing`
- `order.shipped`, with the tracking number
- `order.delivered`
- `order.cancelled`
- `order.payment_failed`

**Consumed by the worker:**
- `payment.completed`, `payment.failed`
- `stock.reservation_failed`, which cancels the order

**Worker job:** cancels PENDING_PAYMENT orders older than `ORDER_PAYMENT_TIMEOUT_MINUTES`.

## Behaviour worth knowing

- **Checkout steps.** Checkout re-reads every item from the catalog (price, status, stock), saves the order, empties the cart, then publishes `order.created`. Stock and payment happen asynchronously.
- **Idempotency.** `Idempotency-Key` is unique per user, so a double submit returns the order already placed.

## Patterns

- **State:** `order_state.py`.
- **Adapter:** the Cart and Catalog clients.
- **Aggregate root:** `Order`.
- **Repository.**
- **Observer:** Kafka.

## Configuration

`CART_SERVICE_URL`, `PRODUCT_CATALOG_SERVICE_URL`, `ORDER_AUTO_PROCESSING`, `ORDER_PAYMENT_TIMEOUT_MINUTES`, `ORDER_EXPIRY_INTERVAL_SECONDS`, `INTERNAL_JWT_SECRET`, `JWT_SECRET`, `DB_*`, `KAFKA_BOOTSTRAP_SERVERS`.

## Run and test

The service runs inside the compose stack (`docker compose up --build -d --wait` at the repository root) and is reached through the gateway at `http://localhost:8000`.

To run its tests in isolation (each service needs its own process, because every service's package is `app`):

```powershell
cd ecommerce-platform\order_service
..\..\.venv\Scripts\python.exe -m pytest -q                 # unit + contract
..\..\.venv\Scripts\python.exe -m pytest -q -m integration  # needs the stack
```

`.\scripts\test.ps1` at the repository root creates `.venv` and runs every service.
