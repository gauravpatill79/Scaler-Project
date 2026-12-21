# Architecture

Backend-only e-commerce platform: six Python/FastAPI services behind a Kong gateway, communicating asynchronously through Kafka. Each service owns its data store.

## System

```mermaid
flowchart LR
    client([Client]) -->|HTTPS| kong[Kong gateway :8000<br/>JWT, rate limits, CORS]
    kong --> ums[user_management_service]
    kong --> pcs[product_catalog_service]
    kong --> cs[cart_service]
    kong --> os[order_service]
    kong --> ps[payment_service]
    kong --> ns[notification_service]

    ums --- mysql[(MySQL 8)]
    pcs --- mysql
    os --- mysql
    ps --- mysql
    ns --- mysql
    pcs --- es[(Elasticsearch)]
    cs --- mongo[(MongoDB)]
    cs --- redis[(Redis cache)]

    os -->|internal service token| cs
    os -->|product re-validation| pcs
    cs -->|product snapshot| pcs

    ums & pcs & cs & os & ps -->|publish| kafka{{Kafka}}
    kafka -->|consume| workers[Workers: catalog stock, cart, order, payment, notification]
```

| Service | Store | Worker (`python -m app.consumer`) | Consumes | Scheduled job in the worker |
|---|---|---|---|---|
| user_management_service | MySQL `user_management_db` | none | none | none |
| product_catalog_service | MySQL `product_catalog_db`, Elasticsearch `products` | stock reservation | `order.created`, `order.cancelled`, `order.payment_failed` | none |
| cart_service | MongoDB `cart_service_db`, Redis | catalog sync | `product.price_changed`, `product.discontinued`, `product.stock_changed` | abandoned carts |
| order_service | MySQL `order_service_db` | payment and stock results | `payment.completed`, `payment.failed`, `stock.reservation_failed` | unpaid-order expiry |
| payment_service | MySQL `payment_service_db` | charging | `order.created`, `order.cancelled` | PENDING reconciliation |
| notification_service | MySQL `notification_service_db`, SES or console | emails | 10 topics (see [EVENTS.md](EVENTS.md)) | parked events |

### Cross-cutting rules

- **Database first, events second.** The database commit decides whether a request succeeded. Kafka publishes and Elasticsearch indexing afterwards are best-effort and logged, so a broker or search outage never fails a committed request.
- **Conditional writes.** Status changes go through conditional writes (orders, payments, sessions, reset tokens, carts) or atomic single statements (stock). A whole-row save of stale data is never used where concurrent changes are possible.
- **At-least-once consumption.**
  - Offsets are committed after handling.
  - A message that keeps failing goes to `dlq.<consumer group>` after 3 attempts.
  - Every handler is idempotent per entity, through unique keys or holds.
- **Identity checked twice.** The gateway checks the JWT, and every service verifies it again. Order-to-Cart calls use a 60-second internal service token signed with a separate secret, and those routes are not exposed by the gateway.
- **Schema migrations.** Each MySQL service owns versioned SQL migrations in `migrations/`, applied by `infra/mysql/migrate.py`, which runs as a compose job before the services start.

Each service follows the same layers:
- `domain/`: entities, enums and exceptions, with no framework imports.
- `repository/`: interfaces plus a concrete store.
- `infrastructure/`: database, messaging, clients, search, email and gateways.
- `services/`: use cases.
- `api/`: routes, DTOs, `dependencies.py` as the composition root, and `security.py`.

Every service has a top-level package named `app`, so services cannot be imported together. Each is tested in its own process, and the JSON fixtures in `contracts/events/` are the shared contract between them.

## Class diagrams

Interfaces are shown with their production implementation; the in-memory test doubles implement the same interfaces.

### user_management_service

```mermaid
classDiagram
    class User {
      id
      email
      status
      role
      failed_login_attempts
      locked_until
      ensure_active()
      ensure_not_locked()
      set_password_hash()
    }
    class UserSession {
      user_id
      refresh_token_hash
      expires_at
      revoked
      is_expired()
    }
    class PasswordResetToken {
      token_hash
      expires_at
      used
      is_valid()
    }
    class UserProfile
    class SocialAccount
    class UserService {
      register()
      get_profile()
      update_profile()
      unlock()
    }
    class AuthService {
      login()
    }
    class SessionService {
      start()
      refresh()
      logout()
    }
    class PasswordResetService {
      request_reset()
      confirm_reset()
    }
    class AuthProvider {
      <<interface>>
      authenticate()
    }
    class EmailPasswordAuthProvider
    class SocialAuthProvider
    class GoogleIdTokenVerifier
    class TokenService {
      <<interface>>
      issue_access_token()
      decode()
    }
    class UserRepository {
      <<interface>>
      add()
      save()
      record_failed_login()
      unlock()
    }
    class SessionRepository {
      <<interface>>
      add()
      revoke_if_active()
      revoke_all_for_user()
    }
    AuthProvider <|.. EmailPasswordAuthProvider
    AuthProvider <|.. SocialAuthProvider
    SocialAuthProvider --> GoogleIdTokenVerifier
    AuthService --> AuthProvider
    AuthService --> SessionService
    SessionService --> TokenService
    SessionService --> SessionRepository
    PasswordResetService --> SessionRepository
    UserService --> UserRepository
    UserRepository ..> User
    SessionRepository ..> UserSession
```

### product_catalog_service

```mermaid
classDiagram
    class Product {
      id
      sku
      price
      status
      stock_quantity
      images
      specifications
    }
    class Category {
      id
      name
      slug
      parent_id
    }
    class ReservationOutcome {
      order_id
      status
      changed
      quantities
      unavailable_product_ids
    }
    class ProductBuilder {
      with_basic_info()
      with_images()
      with_specifications()
      build()
    }
    class ProductService {
      create_product()
      update_price()
      adjust_stock()
      publish_product()
      discontinue_product()
    }
    class StockReservationService {
      handle_order_created()
      handle_order_released()
    }
    class ProductSearchService {
      search()
    }
    class ProductRepository {
      <<interface>>
      add()
      update_price()
      adjust_stock()
      publish()
      discontinue()
    }
    class StockReservationRepository {
      <<interface>>
      reserve()
      release()
    }
    class SearchIndexer {
      <<interface>>
      ensure_index()
      index()
      remove()
    }
    class ProductSearchPort {
      <<interface>>
      search()
    }
    class KafkaStockEventConsumer
    ProductService --> ProductBuilder
    ProductService --> ProductRepository
    ProductService --> SearchIndexer
    StockReservationService --> StockReservationRepository
    StockReservationService --> SearchIndexer
    ProductSearchService --> ProductSearchPort
    KafkaStockEventConsumer --> StockReservationService
    ProductRepository ..> Product
    StockReservationRepository ..> ReservationOutcome
```

### cart_service

```mermaid
classDiagram
    class Cart {
      user_id
      items
      status
      version
      add_item()
      mark_checked_out()
      apply_price()
      apply_availability()
    }
    class CartItem {
      product_id
      name_snapshot
      price_snapshot
      quantity
      unavailable_reason
    }
    class CartService {
      add_item()
      update_quantity()
      remove_item()
      clear_cart()
      mark_checked_out()
      apply_price_change()
      mark_abandoned_carts()
    }
    class CartRepository {
      <<interface>>
      save()
      find_by_user_id()
      find_user_ids_with_product()
      mark_abandoned()
    }
    class CartCache {
      <<interface>>
      get()
      set()
      invalidate()
    }
    class ProductCatalogClient {
      <<interface>>
      get_product()
    }
    class MongoCartRepository
    class RedisCartCache
    class KafkaProductEventConsumer
    Cart "1" *-- "*" CartItem
    CartService --> CartRepository
    CartService --> CartCache
    CartService --> ProductCatalogClient
    CartRepository <|.. MongoCartRepository
    CartCache <|.. RedisCartCache
    KafkaProductEventConsumer --> CartService
```

### order_service

```mermaid
classDiagram
    class Order {
      id
      user_id
      items
      address
      status
      tracking_number
      idempotency_key
      transition_to()
    }
    class OrderItem
    class ShippingAddress
    class OrderState {
      <<interface>>
      allowed_next_states()
    }
    class PendingPaymentState
    class PaidState
    class ProcessingState
    class ShippedState
    class TerminalState
    class OrderService {
      place_order()
      handle_payment_confirmed()
      handle_payment_failed()
      handle_stock_reservation_failed()
      mark_shipped()
      cancel_order()
      expire_unpaid_orders()
    }
    class OrderRepository {
      <<interface>>
      add()
      transition()
      find_pending_payment_before()
    }
    class CartServiceClient {
      <<interface>>
      get_cart()
      checkout()
    }
    class ProductCatalogClient {
      <<interface>>
      get_product()
    }
    class KafkaPaymentEventConsumer
    Order "1" *-- "*" OrderItem
    Order *-- ShippingAddress
    Order ..> OrderState
    OrderState <|.. PendingPaymentState
    OrderState <|.. PaidState
    OrderState <|.. ProcessingState
    OrderState <|.. ShippedState
    OrderState <|.. TerminalState
    OrderService --> OrderRepository
    OrderService --> CartServiceClient
    OrderService --> ProductCatalogClient
    KafkaPaymentEventConsumer --> OrderService
```

### payment_service

```mermaid
classDiagram
    class Payment {
      order_id
      amount
      method
      status
      gateway_reference
      receipt_number
      mark_success()
      mark_failed()
      mark_refunded()
    }
    class PaymentService {
      process_payment()
      handle_order_cancelled()
      refund_payment()
      reconcile_pending()
      get_receipt()
    }
    class PaymentGatewayFactory {
      get_strategy()
    }
    class PaymentGatewayStrategy {
      <<interface>>
      charge()
      refund()
      lookup()
    }
    class CardGatewayStrategy
    class NetBankingGatewayStrategy
    class WalletGatewayStrategy
    class UpiGatewayStrategy
    class SimulatorTestMode
    class PaymentRepository {
      <<interface>>
      create_pending()
      compare_and_set_status()
      record_cancellation()
      is_cancelled()
      find_pending_before()
    }
    class KafkaOrderEventConsumer
    PaymentService --> PaymentGatewayFactory
    PaymentService --> PaymentRepository
    PaymentGatewayFactory --> PaymentGatewayStrategy
    PaymentGatewayStrategy <|.. CardGatewayStrategy
    PaymentGatewayStrategy <|.. NetBankingGatewayStrategy
    PaymentGatewayStrategy <|.. WalletGatewayStrategy
    PaymentGatewayStrategy <|.. UpiGatewayStrategy
    PaymentGatewayStrategy <|.. SimulatorTestMode
    SimulatorTestMode o-- PaymentGatewayStrategy
    KafkaOrderEventConsumer --> PaymentService
```

### notification_service

```mermaid
classDiagram
    class Notification {
      user_id
      recipient
      event_type
      status
      attempts
      dedup_key
      mark_sent()
      mark_failed()
    }
    class ParkedEvent {
      topic
      event
      waiting_for
      dedup_key
    }
    class NotificationService {
      handle_event()
      retry_failed()
      process_parked()
    }
    class NotificationRule {
      template
      source
      build_context
    }
    class EmailTemplate {
      subject
      body
      sensitive
      render()
    }
    class EmailSender {
      <<interface>>
      send()
    }
    class SesEmailSender
    class ConsoleEmailSender
    class NotificationRepository {
      <<interface>>
    }
    class ContactRepository {
      <<interface>>
    }
    class ParkedEventRepository {
      <<interface>>
      park()
      claim()
      find_waiting_for()
    }
    class KafkaNotificationEventConsumer
    NotificationService --> NotificationRule
    NotificationRule --> EmailTemplate
    NotificationService --> EmailSender
    EmailSender <|.. SesEmailSender
    EmailSender <|.. ConsoleEmailSender
    NotificationService --> NotificationRepository
    NotificationService --> ContactRepository
    NotificationService --> ParkedEventRepository
    KafkaNotificationEventConsumer --> NotificationService
```

## Sequences

### Checkout

```mermaid
sequenceDiagram
    autonumber
    participant C as Client
    participant G as Gateway
    participant O as Order
    participant Cart
    participant Cat as Catalog
    participant K as Kafka
    participant P as Payment worker
    participant S as Catalog stock worker
    participant OW as Order worker
    participant N as Notification worker
    C->>G: POST /users/{id}/orders (JWT, Idempotency-Key)
    G->>O: forward (JWT re-verified)
    O->>Cart: GET cart (service token)
    O->>Cat: GET each product (price, status, stock)
    O->>O: INSERT order PENDING_PAYMENT (unique user+key)
    O->>Cart: POST checkout (service token) - cart emptied
    O-->>K: order.created
    O-->>C: 201 order
    par
        K->>S: order.created
        S->>S: reserve all items or none (sorted row locks, hold row)
    and
        K->>P: order.created
        P->>P: INSERT payment PENDING (unique order_id), charge, CAS to SUCCESS
        P-->>K: payment.completed
    and
        K->>N: order.created
        N-->>C: "Order confirmed" email
    end
    K->>OW: payment.completed
    OW->>O: PENDING_PAYMENT -> PAID -> PROCESSING (conditional updates)
    K->>N: payment.completed
    N-->>C: "Payment receipt" email
```

### Cancel

```mermaid
sequenceDiagram
    autonumber
    participant C as Customer
    participant O as Order
    participant K as Kafka
    participant P as Payment worker
    participant S as Catalog stock worker
    participant N as Notification worker
    C->>O: POST /orders/{id}/cancel (owner, while cancellable)
    O->>O: conditional transition to CANCELLED
    O-->>K: order.cancelled
    K->>P: order.cancelled
    P->>P: record cancellation first
    alt no payment yet
        P->>P: nothing to do; a later charge is refused
    else payment PENDING (charge in flight)
        P->>P: charging worker re-checks after the charge and refunds itself
    else payment SUCCESS
        P->>P: CAS SUCCESS -> REFUNDED, gateway refund (exactly one caller wins)
        P-->>K: payment.refunded
    end
    K->>S: order.cancelled
    S->>S: release held quantities (or write a RELEASED tombstone)
    K->>N: order.cancelled, payment.refunded
    N-->>C: cancellation and refund emails
```

### Oversell (two buyers, one unit)

```mermaid
sequenceDiagram
    autonumber
    participant A as Buyer A
    participant B as Buyer B
    participant O as Order
    participant K as Kafka
    participant S as Catalog stock worker
    participant OW as Order worker
    participant P as Payment worker
    A->>O: checkout (stock 1 passes the early check)
    B->>O: checkout (stock still 1, passes too)
    O-->>K: order.created (A), order.created (B)
    K->>S: order.created (A)
    S->>S: UPDATE ... WHERE stock_quantity >= 1 - reserved, stock 0
    K->>S: order.created (B)
    S->>S: conditional UPDATE matches no row - hold FAILED
    S-->>K: stock.reservation_failed (B)
    K->>OW: stock.reservation_failed
    OW->>O: B -> CANCELLED
    O-->>K: order.cancelled (B)
    K->>P: order.cancelled (B)
    P->>P: refuse the charge, or refund it if already charged
```

### Password reset

```mermaid
sequenceDiagram
    autonumber
    participant U as User
    participant UM as User Management
    participant K as Kafka
    participant N as Notification worker
    U->>UM: POST /password-reset/request {email}
    UM->>UM: store SHA-256 of a random token (30 min, single use)
    UM-->>K: user.password_reset_requested {email, reset_token}
    UM-->>U: 202 (same answer for unknown emails)
    K->>N: event
    N-->>U: email with reset link (body redacted in the log table after sending)
    U->>UM: POST /password-reset/confirm {token, new_password}
    UM->>UM: claim token (UPDATE ... WHERE used = FALSE), set bcrypt hash
    UM->>UM: revoke every refresh-token session
    UM-->>K: user.password_reset_completed
    K->>N: event
    N-->>U: "password was changed" email
```
