# Scaler-Project: microservices e-commerce backend

A backend-only, Amazon-style e-commerce platform:
- six Python/FastAPI services behind a Kong API gateway;
- MySQL, MongoDB, Redis and Elasticsearch for storage and search;
- Kafka for asynchronous workflows.

There is no frontend.

| Service | Responsibility | PRD |
|---|---|---|
| [user_management_service](ecommerce-platform/user_management_service/README.md) | Accounts, sign-in (email, Google), sessions, password reset | 1.1–1.4, 6.1–6.2 |
| [product_catalog_service](ecommerce-platform/product_catalog_service/README.md) | Categories, products, search, stock reservation | 2.1–2.3 |
| [cart_service](ecommerce-platform/cart_service/README.md) | Carts (MongoDB and Redis), kept in step with the catalog | 3.1–3.2 |
| [order_service](ecommerce-platform/order_service/README.md) | Checkout and order lifecycle | 3.3, 4.1–4.3 |
| [payment_service](ecommerce-platform/payment_service/README.md) | Simulated gateways, refunds, receipts | 5.1–5.3 |
| [notification_service](ecommerce-platform/notification_service/README.md) | Emails from events (SES or console) | 4.1 and others |

## Quick start (Windows, PowerShell)

Requires Docker Desktop, and Python 3 for the tests.

```powershell
Copy-Item .env.example .env       # optional: override defaults
docker compose up --build -d --wait
.\scripts\test.ps1 -Suite all     # unit, contract, integration and smoke tests
```

- Gateway: http://localhost:8000. Only the gateway is published; `docker-compose.debug.yml` also publishes each service.
- Development admin: `admin@example.com` / `admin-dev-password-change-me`. Services refuse default secrets outside `ENVIRONMENT=development`.
- Emails: written to the `notification-consumer` log (`docker compose logs notification-consumer`).
- Stopping: `docker compose down` stops the stack and keeps the data. `docker compose down -v` deletes the volumes.

## Repository layout

```
ecommerce-platform/<service>/   one FastAPI service each: app/, migrations/, tests/, Dockerfile
contracts/events/               one JSON fixture per Kafka topic (the cross-service contract)
gateway/kong/                   declarative Kong configuration
infra/                          Kafka topic creation, MySQL migration runner
scripts/                        test runner, smoke test, doc generators
docs/                           architecture, traceability, events, OpenAPI
```

## Documentation

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): system diagram, per-service class diagrams, and sequences for checkout, cancel, oversell and password reset.
- [docs/PRD_TRACEABILITY.md](docs/PRD_TRACEABILITY.md): every PRD item mapped to endpoints and tests.
- [docs/EVENTS.md](docs/EVENTS.md): the event catalog, generated from `contracts/events/`.
- [docs/openapi/](docs/openapi/): the OpenAPI document of each service, generated.
- [report/Applied_Software_Project_Report.docx](report/Applied_Software_Project_Report.docx): the project report.

## Limits

Payments go to simulated gateways. The system has only been run with Docker Compose on one machine; there is no load balancer, and the AWS set-up in the report has not been deployed. Google sign-in was tested with a substitute for Google's response, and Amazon SES has not been used. An access token stays valid for up to 30 minutes after signing out. Messages in a dead-letter topic have to be replayed by hand.

`python scripts/benchmark.py` times the main read paths with and without their index, search engine or cache. The cart cache made little difference in those measurements.
