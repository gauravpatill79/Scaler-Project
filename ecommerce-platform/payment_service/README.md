# Payment Service

Charging, refunds and receipts: PRD 5.1–5.3. The gateways are simulated (decision 3), and no card or bank data is stored.

## Layers

```
app/
  domain/          entities, enums, exceptions (no framework imports)
  repository/      interfaces + mysql_repository.py (MySQL `payment_service_db`)
  infrastructure/  db/, gateways/ (one strategy per method, simulator test mode), messaging/ (publisher, consume loop, order consumer)
  services/        use cases
  api/             routes, DTOs, dependencies.py (composition root), security.py (token checks)
  main.py          FastAPI app, /health, /ready; consumer.py (worker with the reconciliation job)
migrations/        versioned SQL applied by infra/mysql/migrate.py
tests/             unit/, contract/, integration/ (marked `integration`)
```

## Endpoints

| Method and path | Access | Purpose |
|---|---|---|
| `GET /api/v1/payments/{id}`, `GET /api/v1/payments/by-order/{order_id}` | owner or admin | Payment |
| `GET /api/v1/payments/{id}/receipt` | owner or admin | Receipt (successful payments only) |
| `POST /api/v1/payments` | admin | Manual charge; checkout charges through `order.created` |
| `POST /api/v1/payments/by-order/{order_id}/refund` | admin | Refund |

## Events

**Published:**
- `payment.completed`, with the receipt number
- `payment.failed`
- `payment.refunded`

**Consumed by the worker:**
- `order.created`: charges the order.
- `order.cancelled`: records the cancellation and refunds or refuses the charge.

**Worker job:** reconciles payments left PENDING longer than `PAYMENT_RECONCILE_AFTER_MINUTES`.

## Behaviour worth knowing

- **Charged at most once.** The PENDING insert, guarded by a unique `order_id`, is the idempotency guard, so a redelivered `order.created` never reaches the gateway twice.
- **Never charged for a cancelled order.** A cancellation is recorded in `order_cancellations` before the payment is read:
  - with no payment yet, a later charge is refused;
  - with a charge in flight, the charging worker re-checks after the charge and refunds itself;
  - with a successful payment, it is refunded.
- **Refunded at most once.** Refunds are a compare-and-set (`SUCCESS` → `REFUNDED`), with the audit row in the same transaction.
- **Reconciliation.**
  - The gateway is asked (`lookup`) about a stuck payment; without a confirmed charge the payment fails, which releases the order's stock.
  - A slow charge that succeeds after reconciliation already failed the payment is voided.
- **Test mode.** `PAYMENT_SIMULATOR_DECLINE_AMOUNTS` (compose: `666.00`) and `PAYMENT_SIMULATOR_LATENCY_MS` make the simulator decline or stall on demand.

## Patterns

- **Strategy and Factory:** payment methods.
- **Decorator:** `SimulatorTestMode`.
- **Aggregate root:** `Payment`.
- **Repository.**
- **Observer:** Kafka.

## Configuration

`PAYMENT_SIMULATOR_DECLINE_AMOUNTS`, `PAYMENT_SIMULATOR_LATENCY_MS`, `PAYMENT_RECONCILE_AFTER_MINUTES`, `PAYMENT_RECONCILE_INTERVAL_SECONDS`, `JWT_SECRET`, `DB_*`, `KAFKA_BOOTSTRAP_SERVERS`.

## Run and test

The service runs inside the compose stack (`docker compose up --build -d --wait` at the repository root) and is reached through the gateway at `http://localhost:8000`.

To run its tests in isolation (each service needs its own process, because every service's package is `app`):

```powershell
cd ecommerce-platform\payment_service
..\..\.venv\Scripts\python.exe -m pytest -q                 # unit + contract
..\..\.venv\Scripts\python.exe -m pytest -q -m integration  # needs the stack
```

`.\scripts\test.ps1` at the repository root creates `.venv` and runs every service.
