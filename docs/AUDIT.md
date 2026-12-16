# Phase 0 Audit

Date: 2026-12-15. Branch: `feature/finish-prd` (from `main` at `e702075`).
Scope: read-only review of the repository against the PRD and the task brief. The only change made is this file.

## 0. Summary

The repository is at an earlier stage than the task brief describes. The six services exist as application code, but:

- **None of the section 5 changes A, B or C are present.** Session management, stock reservation, and the payment cancellation race fix are all missing. Change D (event payload retrofits) is present.
- **There is no deployment or test scaffolding at all.** There is no `docker-compose.yml`, no `.env.example`, no `CONVENTIONS.md`, no `.gitignore` (with or without a dot), no `.gitattributes`, and no tests in any service. Four services have no `requirements.txt`, and four have no `Dockerfile`.
- **`payment_service` cannot start.** `app/infrastructure/messaging/event_publisher.py` does not exist, but it is imported by `api/dependencies.py:6` and `services/payment_service.py:24`.
- **Two User Management flows crash against real MySQL**: profile read/update (PRD 1.3) and password reset confirm (PRD 1.4).
- **Orders never change stock.** No consumer decrements stock, so overselling is not prevented at all.
- **No service validates a token.** Every endpoint, including payment, refund and admin-style ones, is open.

The evidence-level claims in brief section 4 ("[VERIFIED] against a real database", concurrency runs, contract tests) cannot be confirmed from this repository: no test files, fixtures or scripts exist. This audit treats all of it as unverified.

Environment notes:
- The host has Python 3.14 only (`py -0`); `python` on PATH is the Microsoft Store stub.
- Docker CLI 29.9.3 is installed, but the Docker Desktop engine was not running, so nothing in this audit ran against real MySQL, Kafka, Elasticsearch, MongoDB or Redis.
- Host ports 3306, 6379, 9092, 9200, 27017 and 8000–8006 are free.

## 1. Repository layout vs brief section 3

| Brief says | Actual |
|---|---|
| Services at repo root | Services under `ecommerce-platform/<service>/` |
| `docker-compose.yml` at root | **Missing** |
| Root `README.md` describing the system | Root `README.md` contains only `# Scaler-Project` |
| `CONVENTIONS.md`, `.env.example` | **Missing** |
| README per service | Present only for `cart_service`, `product_catalog_service` |
| Dockerfile per service | Present only for `cart_service`, `order_service` |
| `requirements.txt` per service | Present only for `cart_service`, `product_catalog_service`; `order_service/Dockerfile` copies a `requirements.txt` that does not exist |
| `.gitignore` (or misnamed `gitignore`) | Neither exists |
| Tests, in-memory doubles | Doubles exist (`InMemoryEventPublisher`, `InMemoryCartCache`, `InMemorySearchIndexer`, `InMemoryEmailSender`, `InMemoryCartServiceClient`, `InMemoryProductCatalogClient`); no test files, and no in-memory repositories |
| — | Stray directory `ecommerce-platform/app/` containing only empty `__pycache__` folders (untracked; git ignores empty dirs) |
| Consumers: catalog, order, payment, notification | Catalog has **no consumer**; order, payment and notification have one |
| `/health` per service | Present (static `{"status":"ok"}`) |

Line endings: the index is LF everywhere. `core.autocrlf=true` checks the 17 User Management files out as CRLF, including `schema.sql`, which would be bind-mounted into the MySQL container.

## 2. Section 5 change markers

| Change | Marker | Present? | Evidence |
|---|---|---|---|
| A. Session management | `session_service.py`, `MySQLSessionRepository` | **No** | No refresh or logout routes (`user_management_service/app/api/routes.py`); login returns `access_token` only (`routes.py:34-42`). The `user_sessions` table exists (`schema.sql:91-104`) but has no unique key on `refresh_token_hash` and no code uses it. |
| B. Stock wiring | `stock_reservation_service.py`, catalog `event_consumer.py`, hold tables, `stock.reservation_failed` in order consumer | **No** | Catalog has no consumer or hold tables. The order consumer handles only `payment.completed` and `payment.failed` (`order_service/.../event_consumer.py:22-23`). |
| C. Payment cancel race | `handle_order_cancelled`, `compare_and_set_status`, `order_cancellations` | **No** | The `order.cancelled` consumer branch calls `refund_payment` directly (`payment_service/.../event_consumer.py:71-72`). |
| D. Payload retrofits | `reset_token`, `order.created.items`, `payment.completed` receipt/currency/method | **Yes** | `password_reset_service.py:51`, `order_service.py:96-104`, `payment_service.py:72-79` |

## 3. Static checks

- **Syntax**: `compileall` passes for all services (Python 3.14).
- **Imports** (each service in its own process, every module imported): five services OK. **`payment_service` fails**: `ModuleNotFoundError: app.infrastructure.messaging.event_publisher` (for `app.main` and `app.consumer`).
- **ruff** (`E,F,W,DTZ`, line length 120): 9 findings.
  - `order_service/app/services/order_service.py:27-30`: E402 imports after a module constant. The constant `SUPPORTED_PAYMENT_METHODS` sits between import blocks.
  - `cart_service/app/repository/mongo_repository.py:3`: F401 unused `Decimal`.
  - 4 × E501 (overlong lines).
  - With `UP`/`B` added there are 86 more findings: style modernisation plus FastAPI's idiomatic `Depends` defaults (B008). These are not defects and will not be changed.
- **Comment-policy violations**:

| File:line | Text | Problem |
|---|---|---|
| `user_management_service/app/api/dependencies.py:69-70` | "Placeholder — replace with real ... SDK verification" / "Wire up a real provider SDK here" | placeholder, advice to reader |
| `user_management_service/app/services/user_service.py:55` | "simplified: email verification flow omitted from this LLD pass" | session-history narration |
| `order_service/app/domain/order_state.py:41-42` | "in this LLD pass" | session-history narration |
| `order_service/app/infrastructure/messaging/event_consumer.py:2-11` | "first real Kafka consumer… Payment Service does not exist yet" | stale and false |
| `payment_service/app/domain/enums.py:20-21` | "built before this service existed" | development history, not rationale |
| `product_catalog_service/app/services/product_service.py:108-109` | "Called by Order Management Service (via Kafka consumer, not shown here)" | false: no such consumer exists |

## 4. [VERIFY] items (brief section 7)

Method: "Reproduced" means a scratch script outside the repo drove the real service code with in-memory fakes or MySQL-shaped rows and showed the failure. Scripts: `repro/*.py` in the session scratchpad; not committed.

| # | Item | Verdict | Evidence |
|---|---|---|---|
| 1 | Cart not emptied after checkout | **Real, reproduced** | `Cart.mark_checked_out` only sets status (`cart_service/app/domain/models.py:87-91`). `_get_or_create_cart` reuses any cart (`services/cart_service.py:70-72`). After checkout, adding p2 gives status `CHECKED_OUT` and items `[p1, p2]`. Order's `HttpCartServiceClient.get_cart` ignores `status` (`order_service/.../cart_client.py:49-51`). Two `place_order` calls on one cart create two orders. |
| 2 | Quantity not checked against stock | **Real, reproduced** | `is_purchasable = status == ACTIVE and stock_quantity > 0` in both clients (`cart_service/.../product_catalog_client.py:53`, `order_service/.../product_catalog_client.py:45`). Adding 50 units was accepted. Because B is absent, nothing later catches it either. |
| 3 | Naive/aware datetime comparisons | **Real in User Management** (the brief says this was fixed there; it was not). **Dismissed for now** in Order, Payment, Catalog and Notification: none of them compare a DB-read datetime today. It becomes live once expiry and reconciliation jobs are added. | `PasswordResetToken.is_valid` with a naive `expires_at` raises `TypeError: can't compare offset-naive and offset-aware datetimes` (`domain/models.py:70-71`, row built at `repository/mysql_repository.py:168`). Password reset confirm returns 500 against MySQL. |
| 4 | Unguarded Kafka publishes in User Management | **Real, reproduced** | `register` with a failing publisher raises `ConnectionError` after the user row is saved. Same pattern in `user_service.py:61-68,86-89`, `auth_service.py:29-32` and `password_reset_service.py:46-53,74-77`. |
| 5 | Stale overwrite of stock | **Real, reproduced** | `MySQLProductRepository.save` upserts the whole row, including `stock_quantity` (`product_catalog_service/.../mysql_repository.py:15-24`). An interleaved price update over a −3 stock change left stock 10 instead of 7. |
| 6 | Reservations never expire | **Superseded**: there are no reservations at all (B absent), so stock is never decremented by orders. | — |
| 7 | No idempotency key on `place_order` | **Real, reproduced** (two orders from one submit pair; see item 1) | `order_service.py:60-108` |
| 8 | Permanent suspension after 5 failures | **Real, reproduced**: status `SUSPENDED`, no unlock method or endpoint | `user_management_service/app/domain/models.py:111-115` |
| 9 | Social verifier `NotImplementedError`; email verification stubbed | **Real.** `NotImplementedError` is not a `DomainError`, so Google login returns 500. | `dependencies.py:68-70`, `user_service.py:55` |
| 10 | Gateways always approve; no PENDING recovery | **Real** | `payment_gateway.py:36-53`; nothing reads PENDING rows |
| 11 | Notification drops unresolvable events | **Real** | `notification_service.py:64-67`. It also affects every social-login user: social sign-up publishes no `user.registered`, so no contact is ever recorded. |
| 12 | Consumer drops after retries | **Real, and worse**: there are no retries at all. Every consumer catches, logs and auto-commits. | `order .../event_consumer.py:60-66`, `payment .../event_consumer.py:61-74`, `notification .../event_consumer.py:53-57` |
| 13 | Access tokens not revocable | **Real, and worse**: there is no refresh, no logout and no server-side session (A absent) | `token_service.py` |
| 14 | Reset token in Kafka event and console log | **Real** | `password_reset_service.py:51`; `ConsoleEmailSender` logs the full body (`email_sender.py:62-68`). The DB body is redacted after sending; the log is not. |
| 15 | `/health` does not check dependencies | **Real** | every `main.py` |
| 16 | Default secrets accepted silently | **Real** for `JWT_SECRET` default `change-me-in-production` (`token_service.py:28`). `dev-secret-change-me` appears nowhere. |
| 17 | `kafka-python==2.0.2` on Python ≥ 3.12 | **Real, reproduced on 3.14**: `ModuleNotFoundError: No module named 'kafka.vendor.six.moves'`. Dockerfiles use 3.11, so containers are unaffected. The host has only 3.14, so local tests that touch Kafka code need a different client or a 3.11 interpreter. |
| 18 | `bitnami/kafka:3.7` not pullable | **Real.** Docker Hub returns `404: tag '3.7' not found` for `bitnami/kafka`. The image now lives only under `bitnamilegacy/kafka` (unmaintained). `apache/kafka` publishes current tags (4.3.x / 4.4.0). |
| 19 | Init scripts run once; no migrations | **Real, but different from the brief.** There is no compose file, so nothing mounts the schemas yet. The schemas lack the brief's later additions (sessions unique key, hold tables, `order_cancellations`). `orders.payment_method` is present. There are no migrations of any kind. |
| 20 | MariaDB vs MySQL 8 differences | **Not reproduced** (no engine). Code reading: `VALUES()` in `ON DUPLICATE KEY UPDATE` is used in 6 repositories; MySQL 8.0.20+ deprecates it with a warning, but it still works. ENUM and `UTC_TIMESTAMP()` usage is standard. To be confirmed in Phase 1. |
| 21 | Mongo init path, ES healthcheck, start order | **Not applicable yet**: no compose file exists. `mongo_init.js` uses `getSiblingDB`, which is compatible with `/docker-entrypoint-initdb.d/`. |
| 22 | Search returns nothing in real ES | **Very likely real; not yet reproduced** (no engine). No index is created with a mapping (`elasticsearch_adapter.py`). The search filters `term: {status: "ACTIVE"}` and `term: {category_id: <uuid>}` (`:82-84`) on dynamically mapped `text` fields. ES hosts are also hard-coded to `http://localhost:9200` with no env override (`:55,68`), so in a container indexing silently fails. |

## 5. Further defects found

Severity scale: **Critical**: the system cannot run, or money or stock goes wrong. **High**: a PRD flow is broken. **Medium**: a correctness gap under concurrency or outage. **Low**: robustness or hygiene.

### Critical
- **C1. Payment service import error**: see §3.
- **C2. Charge after cancel.** If `order.cancelled` arrives before the payment row exists, `refund_payment` raises `PaymentNotFoundError` and the consumer drops the event. The later `order.created` then charges successfully and publishes `payment.completed`. Reproduced: final status `SUCCESS` for a cancelled order. Order Service then fails `CANCELLED→PAID`, logs it and drops it, so the customer stays charged. (`payment_service.py:121-124`, `event_consumer.py:71-72`)
- **C3. Orders never decrement stock.** There is no consumer and no reservation, so "no product can be oversold" fails entirely.
- **C4. Kafka producers ignore configuration and are built per request.** User Management and Catalog hard-code `localhost:9092` (`user_management_service/.../event_publisher.py:37`, `product_catalog_service/.../event_publisher.py:31`), so in a container every publish fails. In every service, `get_event_publisher()` constructs `KafkaProducer` inside the request's dependency chain. `lru_cache` does not cache exceptions, so while Kafka is unreachable every request to every service fails with `NoBrokersAvailable`, even where the publish itself is "best-effort". Each `publish` also calls `flush()`. If the broker drops after startup, `send` blocks up to `max_block_ms` (60 s) before `_safe_publish` swallows the error.

### High
- **H1. Profile read/update crash on MySQL.** `UserProfile(**row)` receives the schema's `updated_at` column, and `UserProfile` has no such field. Reproduced `TypeError`. (`user_management_service/.../mysql_repository.py:114`)
- **H2. Password reset confirm crashes on MySQL**: item 3.
- **H3. Order status lost update.** `MySQLOrderRepository.save` writes status unconditionally (`mysql_repository.py:13-23`). Reproduced: a consumer that read PENDING then saved PAID overwrote a concurrent customer cancel, leaving `PAID`.
- **H4. No authentication or authorization anywhere** outside login. `POST /api/v1/payments` lets any caller create a SUCCESS payment for any order id with any amount. Refund, ship, deliver, price and stock are all open.
- **H5. Social login returns 500 and publishes no `user.registered`** (item 9, item 11).

### Medium
- **M1. Payment `process_payment` is check-then-act** (`payment_service.py:45-48`). With fakes, two concurrent `order.created` deliveries charged twice. Against MySQL, the second PENDING upsert hits `uq_payment_order`, and its audit insert then fails the FK on a non-existent `payment.id`. The transaction rolls back before the gateway call, so no double charge occurs. The protection is accidental, though, and surfaces as an unhandled exception.
- **M2. Cart lost updates and first-write race.** `replace_one` of the whole document loses concurrent item changes. Two concurrent first adds build two `Cart`s with different `_id`s: one upsert hits the unique `user_id` index or tries to change `_id`, and returns 500. (`mongo_repository.py:59-60`)
- **M3. Password reset token reuse race.** `confirm_reset` reads the token, then `mark_used` updates unconditionally (`mysql_repository.py:170-173`). Two concurrent confirms both succeed.
- **M4. Duplicate-key races surface as 500.** `register` (`exists_by_email`, then insert) and `create_product` (`exists_by_sku`, then insert) are guarded by unique keys, so integrity holds, but the loser gets 500 instead of 409. A product with an unknown `category_id` also returns 500 (FK).
- **M5. Search index host hard-coded**: item 22.
- **M6. Order tracking (4.3)** exposes only the current status and tracking number. `order_status_history` is written but never read.

### Low
- **L1.** Catalog has a `discontinue_product` service method but no route.
- **L2.** `SocialAccount(**row)` leaves `provider` as a string, not an enum.
- **L3.** `order_service.py` E402 import ordering.
- **L4.** Stray `ecommerce-platform/app/` folder.
- **L5.** No `.gitignore`. The working tree accumulates `__pycache__`.

### Documentation vs code
- `product_catalog_service/README.md` and the `product_service.py:108` docstring describe an Order-driven stock consumer that does not exist.
- The `order_service` consumer docstring says Payment Service does not exist.
- The brief's sections 3–5 describe sessions, stock holds, cancellation records, a compose stack and tests that are not in the repository.

## 6. PRD traceability (current state)

| PRD | Status | Where | Tested |
|---|---|---|---|
| 1.1 Registration (email) | Implemented | `POST /api/v1/users/register` | No tests |
| 1.1 Registration (social) | **Partial / broken** | `SocialAuthProvider`; verifier raises → 500 | No |
| 1.2 Login | Implemented (email/password, bcrypt); permanent lockout | `POST /api/v1/users/login` | No |
| 1.3 Profile | **Broken on MySQL** (H1) | `GET/PATCH /api/v1/users/{id}/profile` | No |
| 1.4 Password reset | **Broken on MySQL** (H2); link email implemented | `POST /api/v1/users/password-reset/{request,confirm}` | No |
| 2.1 Browse by category | Implemented | `GET /api/v1/categories/tree`, `GET /api/v1/categories/{id}/products` | No |
| 2.2 Product details | Implemented (images, specs, description) | `GET /api/v1/products/{id}` | No |
| 2.3 Search | **Likely non-functional** (item 22) | `GET /api/v1/search` | No |
| 3.1 Add to cart | Implemented; no quantity check | `POST /api/v1/carts/{user_id}/items` | No |
| 3.2 Cart review | Implemented | `GET /api/v1/carts/{user_id}` | No |
| 3.3 Checkout | **Partial**: address and method captured; cart reuse (1), no idempotency (7), no stock (C3) | `POST /api/v1/users/{user_id}/orders` | No |
| 4.1 Order confirmation | Implemented (response plus `order.created` email) | order + notification | No |
| 4.2 Order history | Implemented | `GET /api/v1/users/{user_id}/orders` | No |
| 4.3 Order tracking | Partial (M6) | `GET /api/v1/orders/{id}/tracking` | No |
| 5.1 Payment options | Partial: four simulated methods | `payment_gateway.py` | No |
| 5.2 Secure transactions | **Partial**: no instrument data stored, audit log present; but C1, C2, H4 | payment service | No |
| 5.3 Receipt | Implemented in code; service cannot start (C1) | `GET /api/v1/payments/{id}/receipt`, receipt email | No |
| 6.1 Secure authentication | **Partial**: bcrypt and JWT issued, never verified (H4); default secret | — | No |
| 6.2 Session management | **Missing** (A absent): 30-minute access token only, no refresh or logout | — | No |

## 7. Proposed identity mechanism (for Phase 3)

Kong validates the JWT (HS256, `iss` claim matched to a Kong consumer) and forwards the claims as `X-User-Id` and `X-User-Role`. Each service still re-verifies the bearer token itself with the shared `JWT_SECRET`, through a small per-service FastAPI dependency. The headers are treated as hints only, never as authority. A request that reaches a service directly on the internal network is therefore still refused.

Service-to-service calls (Order→Cart, Order→Catalog) use a separate internal route set. Those routes are not exposed by Kong and are authenticated with a service token signed by a separate `INTERNAL_JWT_SECRET`. The token service adds `iss` and `role` to new tokens; verification accepts tokens without `iss` until the 30-minute access TTL has passed, which keeps the change backward-compatible.

## 8. Blocking questions

See section 9 of the brief, plus three questions raised by this audit. They are asked in chat at the end of Phase 0.

## 9. Phase 1–2 status (updated 2026-12-15)

### Findings added after Phase 0

| Id | Severity | Finding | Status |
|---|---|---|---|
| N1 | Critical | `MySQLUserRepository.save` was `INSERT … ON DUPLICATE KEY UPDATE`. MySQL applies the update clause on **any** unique key, so a registration that lost a race on `uq_users_email` would overwrite the existing account's `password_hash` (account takeover). | Fixed: `add` is a plain INSERT mapping duplicates to 409; `save` is an UPDATE by id. Integration test: 8 concurrent registrations, one winner, original password kept. |
| N2 | High | Same upsert pattern on products: a create racing on `uq_product_sku` overwrote another product's name, price and stock. | Fixed: `add` is a plain INSERT (duplicate → 409, unknown category → 404). |
| N3 | Medium | mysql-connector's `rowcount` counts *changed* rows, so a conditional UPDATE that writes the current value reports 0 and looks like "not found". Found by the catalog integration test: setting a price to its current value. | Fixed for the catalog pool with `ClientFlag.FOUND_ROWS`. The other services' conditional updates always change the row, so they are unaffected. |
| N4 | Medium | Each service's MySQL pool has 10 connections, and `get_connection` **raises** when they are all in use instead of waiting. FastAPI runs sync endpoints on up to 40 threads, so bursts above 10 concurrent DB requests return 500. | Open. The integration tests use 8 workers for this reason. Planned for Phase 4 (configurable pool size plus a bounded wait). |

### [VERIFY] items fixed in Phase 2 (each with a regression test)

| # | Fix | Tests |
|---|---|---|
| 1 | Checkout empties the cart; adding afterwards reopens it as ACTIVE | `cart_service/tests/unit/test_checkout_lifecycle.py` |
| 2 | Requested quantity checked against stock at add-to-cart, quantity update and checkout (reservation remains the binding check) | `cart_service/tests/unit/test_stock_validation.py`, `order_service/tests/unit/test_order_lifecycle.py` |
| 3 | DATETIMEs read from MySQL tagged UTC (User Management, Order) | `user_management_service/tests/unit/test_mysql_row_mapping.py`, integration `test_password_reset_flow_revokes_sessions` |
| 4 | User Management publishes are best-effort after commit | `test_publish_resilience.py` |
| 5 | Stock, price, publish and discontinue are atomic single-statement updates; no whole-row save | `test_product_writes.py`, integration `test_price_updates_and_publishes_do_not_lose_reservations` |
| 7 | `Idempotency-Key` header on place order, unique per user | `test_order_lifecycle.py`, integration `test_concurrent_submits_with_one_key_create_one_order` |
| 22 | `products` index created with an explicit mapping | Reproduced and verified against ES 8.15 (0 hits vs 1); smoke step "search finds it with a typo and category filter" |

### Section 5 changes now implemented

- **A (sessions):** refresh-token rotation, reuse detection, logout, revocation on password reset. Unit tests plus an 8-thread concurrent-refresh test on MySQL.
- **B (stock):** all-or-nothing reservation with sorted lock order, per-order holds with tombstones, release on cancel and on payment failure, `stock.reservation_failed` cancels the order. Integration tests: 20 buyers for 10 units; 200 opposite-order multi-item reservations with no deadlock.
- **C (payment race):** cancellation recorded first, compare-and-set refunds. Integration test: 120 orders charged and cancelled concurrently on MySQL, none charged, no double refunds.

Also fixed: H1 (profile crash), H3 (order lost update: conditional transitions), M1 (payment duplicate guard is now the insert itself), M3 (reset token single use under concurrency), M4 (duplicate races return 409), L1 (discontinue route), item 15 (`/ready`), item 17 (Kafka client), item 18 (Kafka image), item 19 (versioned migrations with a runner).

### Still open

- 6: unpaid-order expiry.
- 8, 16: lockout and default secrets (Phase 3).
- 9, 10 (PENDING reconciliation), 11, 12 (dead-letter topic), 13, 14.
- H4: authorization (Phase 3).
- M2: cart lost updates.
- M6: order tracking history.
- N4: connection pool.

The smoke test passes 56/56 against the compose stack.

## 10. Phase 3 status (authentication and authorization)

| Item | Resolution |
|---|---|
| H4 / PRD 6.1 | **Gateway:** Kong 3.9.5 in DB-less mode (`gateway/kong/kong.yml`) routes every public endpoint, validates JWTs (credential keyed on `iss`), applies rate limits (600/min per IP globally, 60/min on the public auth routes) and CORS. It is the only service port published to the host; `docker-compose.debug.yml` publishes the services for debugging. **Services:** every service re-verifies the bearer token itself (`app/api/security.py`), so a request that bypasses the gateway on the internal network gets 401 (verified from inside the order container against Cart, Payment and Catalog). |
| Roles | `users.role` (CUSTOMER, ADMIN) added by migration `0003`. Access tokens carry `iss` and `role`. Tokens issued earlier, without them, are treated as CUSTOMER by the services until they expire (30 minutes); the gateway rejects them. The first admin comes from `ADMIN_BOOTSTRAP_EMAIL/PASSWORD`, created only if absent and never by promoting an existing account. |
| Authorization matrix | **Public:** register, login, refresh, logout, password reset, catalog reads, search. **Owner only:** profile, cart, notification history, placing an order. **Owner or admin:** order, tracking, order history, payment, receipt. **Admin:** catalog writes, order processing/ship/deliver, manual payment, refund, notification retry, user unlock. **Customer cancel:** own order, while the state machine allows it (409 otherwise). **Internal only** (not routed by the gateway; needs an internal SERVICE token signed with `INTERNAL_JWT_SECRET`): cart checkout and Order's read of a user's cart. |
| 8 | Permanent suspension replaced by a time-based lockout (`LOGIN_MAX_FAILED_ATTEMPTS`=5, `LOGIN_LOCKOUT_MINUTES`=15). The counter is incremented atomically in SQL (integration test: concurrent guesses all counted). `POST /api/v1/users/{id}/unlock` (admin) clears a lockout or suspension. Migration `0003` restores accounts suspended by the old rule, the only code path that suspended. |
| 16 | Every service refuses to start outside `ENVIRONMENT=development` if `JWT_SECRET` (and, for Cart and Order, `INTERNAL_JWT_SECRET`) is the default or shorter than 32 bytes; User Management also refuses the default bootstrap admin password. Verified with real containers. |
| Order → Cart | Order mints a 60-second SERVICE token per call. A missing cart (404) is now an empty cart (409 "no items") rather than 503 "Cart Service unreachable". |

**Deviation from decision 1:** open-source Kong cannot copy JWT claims into request headers; that needs Kong Enterprise or a custom plugin. The gateway therefore forwards only its consumer headers, and identity comes from each service's own verification of the token, which is the stricter half of the "both" decision.

**Tests:** an authorization matrix per service (no token → 401, another user's token → 403, customer on admin route → 403, correct principal allowed); token and secret rules; lockout; bootstrap; internal-token client. Smoke scenario `authorization` runs the same checks through the gateway and confirms the service ports are closed.

**Still open from this area:** 13 (an access token stays valid until it expires after logout or password reset; refresh tokens are revoked immediately); 14 (reset token in a Kafka event and the console log, development only); 9 (Google sign-in, Phase 4).

## 11. Phase 4 status (remaining PRD and design gaps)

| Item | Resolution | Verified by |
|---|---|---|
| 1.1 / 9: social sign-in | Google ID tokens verified with `google-auth` against `GOOGLE_CLIENT_ID` (signature, expiry, issuer, audience). First sign-in creates the account, a profile and a `user.registered` event. A Google identity links to an existing email account only when Google reports the email verified. Concurrent first sign-ins converge on one link. Unconfigured → 503 instead of the earlier 500. Facebook and Apple are not offered (decision 6). | `test_social_login.py` (verifier mocked at the google-auth boundary; no live Google call was made) |
| Decision 5 | `payment.completed` moves an order PAID → PROCESSING (`ORDER_AUTO_PROCESSING`, default on); admins ship and deliver. Redelivery is a no-op, and an order left PAID by an interrupted delivery is completed. | `test_fulfilment_and_expiry.py`, smoke |
| 6: reservations never expire | The order worker cancels PENDING_PAYMENT orders older than `ORDER_PAYMENT_TIMEOUT_MINUTES` (30). `order.cancelled` then releases the stock hold and blocks or refunds a late charge. Conditional transitions skip orders paid meanwhile. Migration `0003` adds the index. | `test_fulfilment_and_expiry.py` |
| 10: stuck PENDING payments | The payment worker reconciles payments PENDING longer than `PAYMENT_RECONCILE_AFTER_MINUTES` (10) by asking the gateway (`lookup`): a confirmed charge completes (or refunds if the order was cancelled); otherwise the payment fails, which releases stock. If a slow live charge finishes after reconciliation failed the payment, the worker voids that charge. | `test_reconciliation.py` |
| Cart (PRD 3.2) | A cart worker consumes `product.price_changed` (line price updated), `product.discontinued` and `product.stock_changed` (line flagged with `unavailable_reason`; the API shows `available`). ACTIVE carts untouched for `CART_ABANDON_AFTER_DAYS` (7) become ABANDONED and reopen with their items on the next add. | unit tests; Mongo integration; smoke "catalog changes reach carts" |
| M2: cart lost updates | Cart documents carry a version; a save matches the version read, and a conflicting save is re-applied to fresh data. Concurrent first writes hit the unique `user_id` index. | unit and Mongo integration (4 concurrent adds all kept) |
| 11: notification drops events | Events without a resolvable recipient are parked in `parked_events` with the contact they wait for, processed when `user.registered` or `order.created` records it, retried by a periodic job, and dropped after `PARKED_EVENT_TTL_HOURS` (72) with a warning. | `test_parking.py`, MySQL integration |
| 12: consumer drops after retries | Every worker uses `consumer_loop.py`: manual offset commit after handling, 3 attempts with backoff, then the unchanged message goes to `dlq.<consumer group>` with origin and error headers. SIGTERM stops between messages and leaves the group cleanly. Workers restart on failure. | unit tests; on the real broker a poison message on `order.created` reached all three DLQs with headers; a worker stopped in 3 s on SIGTERM |
| N4: pool exhaustion | Pools wait up to `DB_POOL_TIMEOUT_SECONDS` for a free connection instead of failing at once; size from `DB_POOL_SIZE` (APIs 20, workers 4). MySQL `max_connections` raised to 300 in compose, because the pools open connections eagerly; 9 processes × 20 exceeded the default of 151 (found when the stack failed readiness). | MySQL integration: 16 concurrent queries through a pool of 4 |
| Schema migrations | Done in Phase 2 (`infra/mysql/migrate.py`); this phase added user `0003`, order `0003` and notification `0002`, applied to the existing volume by the compose `migrate` job. | stack start-up log |

Not implemented, by decision: a real PSP adapter (decision 3) and HTML email templates. Still open: item 13 (access tokens remain valid until expiry), item 14 (reset token in a Kafka event and the development console log).

Totals at the end of Phase 4: 154 unit tests, 22 integration tests (MySQL, MongoDB), smoke 78/78 through the gateway.
