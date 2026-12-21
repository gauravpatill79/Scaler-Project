# PRD traceability

Each PRD requirement mapped to its endpoints (as routed by the gateway at `http://localhost:8000`), the code that implements it, and the tests that prove it.

Test paths are relative to `ecommerce-platform/<service>/tests/`. "Smoke" refers to steps in `scripts/smoke_test.py`, which runs against the compose stack through the gateway.

## Status

All requirements are implemented; there is a caveat on 5.1. Run `.\scripts\test.ps1 -Suite all` to re-verify.

| PRD | Requirement | Status |
|---|---|---|
| 1.1 | Registration (email, social) | Implemented: email/password and Google |
| 1.2 | Login | Implemented |
| 1.3 | Profile management | Implemented |
| 1.4 | Password reset by secure link | Implemented |
| 2.1 | Browse by category | Implemented |
| 2.2 | Product details | Implemented |
| 2.3 | Keyword search | Implemented (Elasticsearch, fuzzy) |
| 3.1 | Add to cart | Implemented |
| 3.2 | Cart review | Implemented |
| 3.3 | Checkout (address, payment method) | Implemented |
| 4.1 | Order confirmation | Implemented |
| 4.2 | Order history | Implemented |
| 4.3 | Order tracking | Implemented (current status and tracking number) |
| 5.1 | Multiple payment options | Implemented with simulated gateways (no real PSP, decision 3) |
| 5.2 | Secure transactions | Implemented |
| 5.3 | Payment receipt | Implemented |
| 6.1 | Secure authentication | Implemented |
| 6.2 | Session management | Implemented |

## Details

### 1. User management (user_management_service)

| PRD | Endpoints | Implementation | Tests |
|---|---|---|---|
| 1.1 Registration | `POST /api/v1/users/register`; `POST /api/v1/users/login` with `provider: GOOGLE` and `id_token` (first sign-in registers) | `UserService.register`; `SocialAuthProvider` with `GoogleIdTokenVerifier` (links to an existing account only for a Google-verified email); `user.registered` event | `unit/test_registration.py`, `unit/test_social_login.py`, integration `test_concurrent_registration_with_one_email_keeps_the_first_password`; smoke "register" |
| 1.2 Login | `POST /api/v1/users/login` | `AuthService.login`, `EmailPasswordAuthProvider` (bcrypt; 5 failures lock the account for 15 minutes; admin `POST /api/v1/users/{id}/unlock`) | `unit/test_lockout.py`, integration `test_concurrent_failed_logins_are_all_counted_and_lock`; smoke "login" |
| 1.3 Profile | `GET`, `PATCH /api/v1/users/{id}/profile` (owner only) | `UserService.get_profile` / `update_profile` | `unit/test_authorization.py`, integration `test_profile_read_and_update`; smoke authorization scenario |
| 1.4 Password reset | `POST /api/v1/users/password-reset/request` (always 202), `.../confirm` | `PasswordResetService` (SHA-256 of a single-use token, 30-minute expiry, claimed atomically, revokes all sessions); email from Notification | `unit/test_password_reset.py`, integration `test_password_reset_flow_revokes_sessions`, `test_concurrent_reset_confirms_have_one_winner`; smoke "password reset path" |

### 2. Product catalog (product_catalog_service)

| PRD | Endpoints | Implementation | Tests |
|---|---|---|---|
| 2.1 Browse by category | `GET /api/v1/categories/tree`, `GET /api/v1/categories/{id}/products` | `CategoryService.get_tree`, `ProductService.list_by_category` | `unit/test_authorization.py` (public reads); smoke "browsing is public" |
| 2.2 Product details | `GET /api/v1/products/{id}` (images, description, specifications, price, stock) | `ProductService.get_product`, `ProductBuilder` | smoke "product is ACTIVE with stock 5" |
| 2.3 Search | `GET /api/v1/search?q=&category_id=` | `ElasticsearchProductSearchAdapter` (fuzzy `multi_match`; `products` index created with an explicit mapping so the exact-value filters match) | smoke "search finds it with a typo and category filter (Elasticsearch)"; the mapping was verified against Elasticsearch 8.15 (audit item 22) |

Catalog administration (admin only): `POST /api/v1/products`, `PATCH .../price`, `PATCH .../stock`, `POST .../publish`, `POST .../discontinue`, `POST /api/v1/categories`. Tests: `unit/test_product_writes.py`, `unit/test_authorization.py`, integration `test_mysql_stock.py`.

### 3. Cart and checkout (cart_service, order_service)

| PRD | Endpoints | Implementation | Tests |
|---|---|---|---|
| 3.1 Add to cart | `POST /api/v1/carts/{user_id}/items` (owner) | `CartService.add_item` (quantity checked against stock; versioned save) | `unit/test_stock_validation.py`, `unit/test_catalog_events_and_concurrency.py`, integration `test_mongo_cart.py`; smoke "add to cart" |
| 3.2 Cart review | `GET /api/v1/carts/{user_id}` (lines with price, quantity, line total, availability; subtotal) | `CartService.get_cart` (Redis cache-aside over MongoDB); prices and availability follow catalog events | `unit/test_catalog_events_and_concurrency.py`; smoke "cart shows price, quantity, subtotal", "catalog changes reach carts" |
| 3.3 Checkout | `POST /api/v1/users/{user_id}/orders` with `address`, `payment_method` (`CARD`, `NET_BANKING`, `WALLET`, `UPI`) and optional `Idempotency-Key` | `OrderService.place_order` (re-validates every item with the catalog, empties the cart through an internal service call, publishes `order.created`); stock reserved by the catalog worker | `order: unit/test_order_lifecycle.py`, integration `test_concurrent_submits_with_one_key_create_one_order`; `cart: unit/test_checkout_lifecycle.py`; `catalog: unit/test_stock_reservation.py`; smoke happy, cancel and oversell paths |

### 4. Order management (order_service)

| PRD | Endpoints | Implementation | Tests |
|---|---|---|---|
| 4.1 Order confirmation | Response of the checkout call; confirmation email | `order.created` → Notification template "Order … confirmed" | `notification: contract/test_event_contracts.py`; smoke "order confirmation email sent" |
| 4.2 Order history | `GET /api/v1/users/{user_id}/orders` (owner or admin) | `OrderService.list_orders` | smoke "order history lists the DELIVERED order" |
| 4.3 Order tracking | `GET /api/v1/orders/{id}/tracking`, `GET /api/v1/orders/{id}`; shipped and delivered emails | State machine PENDING_PAYMENT → PAID → PROCESSING → SHIPPED → DELIVERED (and CANCELLED, PAYMENT_FAILED); admin `processing`/`ship`/`deliver`; customer `cancel` | `unit/test_fulfilment_and_expiry.py`, `unit/test_order_lifecycle.py`, `unit/test_authorization.py`; smoke "tracking shows SHIPPED and TRK123" |

### 5. Payment (payment_service)

| PRD | Endpoints | Implementation | Tests |
|---|---|---|---|
| 5.1 Payment options | Method chosen at checkout | Strategy per method behind `PaymentGatewayFactory`; simulated gateways with a test mode for declines and latency | `unit/test_simulator_test_mode.py`; smoke "payment failure path" |
| 5.2 Secure transactions | Charging happens only from `order.created`; refunds and manual charges are admin only | No instrument data stored; idempotent per order (unique insert); cancellation recorded before charging and compare-and-set refunds (never charged for a cancelled order, never refunded twice); stuck PENDING payments reconciled; audit log in `payment_transactions` | `unit/test_cancellation_race.py`, `unit/test_reconciliation.py`, integration `test_charge_versus_cancel` (120 concurrent pairs on MySQL); smoke cancel and oversell paths |
| 5.3 Payment receipt | `GET /api/v1/payments/{id}/receipt`, `GET /api/v1/payments/by-order/{order_id}` (owner or admin); receipt email | `PaymentService.get_receipt`; `payment.completed` carries `receipt_number` | `unit/test_authorization.py`; smoke "receipt endpoint", "payment receipt email sent" |

### 6. Authentication (all services, gateway)

| PRD | Endpoints | Implementation | Tests |
|---|---|---|---|
| 6.1 Secure authentication | Every non-public route | Kong validates the JWT (HS256, `iss`); every service verifies it again (`app/api/security.py`) and enforces owner, admin and internal-service rules; services refuse to start with a default secret outside development; bcrypt passwords; rate limits on credential endpoints | `unit/test_authorization.py` in every service, `user_management: unit/test_security.py`; smoke "authorization" scenario (including closed service ports) |
| 6.2 Session management | `POST /api/v1/users/login`, `/refresh`, `/logout` | 30-minute access JWT plus a rotating opaque refresh token (SHA-256 stored; 7 days); reuse of a rotated token revokes every session; password reset revokes every session | `unit/test_sessions.py`, integration `test_concurrent_refresh_with_one_token_has_one_winner`; smoke "refresh rotates the refresh token", "existing refresh token revoked by the reset" |

## Known limits

- **Access tokens are not revoked server-side.** An access token stays valid until it expires, up to 30 minutes after logout or a password reset. Refresh tokens are revoked immediately.
- **The reset token is visible in development.** It travels in the `user.password_reset_requested` event, and in development the console email backend writes the link to the worker log.
- **Only Google sign-in is available.** Facebook and Apple are not offered (decision 6).
