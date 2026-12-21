# Notification Service

Emails triggered by events from the other services: confirmations, receipts, shipping, password reset and welcome emails. It sends through Amazon SES, or writes to the log in development.

## Layers

```
app/
  domain/          entities, enums, exceptions (no framework imports)
  repository/      interfaces + mysql_repository.py (MySQL `notification_service_db`)
  infrastructure/  db/, email/ (SES, console and in-memory senders), messaging/ (consume loop, consumer)
  services/        use cases
  api/             routes, DTOs, dependencies.py (composition root), security.py (token checks)
  main.py          FastAPI app, /health, /ready; consumer.py (worker with the parked-event job)
migrations/        versioned SQL applied by infra/mysql/migrate.py
tests/             unit/, contract/, integration/ (marked `integration`)
```

## Endpoints

| Method and path | Access | Purpose |
|---|---|---|
| `GET /api/v1/users/{user_id}/notifications` | owner | Delivery history |
| `POST /api/v1/notifications/retry-failed` | admin | Retries failed sends |

## Events

**Consumed:**
- `user.registered`
- `user.password_reset_requested`
- `user.password_reset_completed`
- `order.created`
- `order.shipped`
- `order.delivered`
- `order.cancelled`
- `payment.completed`
- `payment.failed`
- `payment.refunded`

Each topic maps to one rule (template, recipient source, context builder) in `services/notification_rules.py`.

**Published:** none.

**Worker job:** retries parked events and drops those older than `PARKED_EVENT_TTL_HOURS`.

## Behaviour worth knowing

- **Recipients.** Recipients come from local projections: `user.registered` records the user's email and `order.created` records the order's user.
- **Parked events.** An event whose recipient is not known yet is parked in `parked_events` with the contact it waits for, then processed when that contact arrives.
- **Deduplication.** Each event gets a key from its topic, entity id and timestamp, so a redelivery never sends twice.
- **Failed sends.** These are recorded on the row and retried on request.
- **Password-reset privacy.** The reset email body is redacted in the database after sending. The development console backend does write the link to the worker log (audit item 14).

## Patterns

- **Rule table:** the Open/Closed principle for new notifications.
- **Adapter:** the email senders.
- **Repository.**
- **Observer:** Kafka.

## Configuration

`EMAIL_BACKEND` (`console` or `ses`), `EMAIL_FROM_ADDRESS`, `AWS_REGION`, `STORE_NAME`, `PASSWORD_RESET_URL_BASE`, `MAX_DELIVERY_ATTEMPTS`, `PARKED_EVENT_TTL_HOURS`, `PARKED_EVENT_INTERVAL_SECONDS`, `JWT_SECRET`, `DB_*`, `KAFKA_BOOTSTRAP_SERVERS`.

## Run and test

The service runs inside the compose stack (`docker compose up --build -d --wait` at the repository root) and is reached through the gateway at `http://localhost:8000`.

To run its tests in isolation (each service needs its own process, because every service's package is `app`):

```powershell
cd ecommerce-platform\notification_service
..\..\.venv\Scripts\python.exe -m pytest -q                 # unit + contract
..\..\.venv\Scripts\python.exe -m pytest -q -m integration  # needs the stack
```

`.\scripts\test.ps1` at the repository root creates `.venv` and runs every service.
