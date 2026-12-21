# Event catalog

Generated from `contracts/events/*.json` by `scripts/gen_events_doc.py`; do not edit by hand.

Envelope of every event: `event_type`, the entity id (`user_id`, `product_id`, `order_id` or `payment_id`, which is also the Kafka message key), `payload`, and `occurred_at` (ISO-8601 with offset). Amounts and prices are decimal strings. A message that a consumer cannot process after 3 attempts is copied unchanged to `dlq.<consumer group>` with `dlq.*` headers naming its origin and the error.

| Topic | Publisher | Consumers | Key | Payload fields |
|---|---|---|---|---|
| `cart.checked_out` | cart_service | none | `user_id` | `item_count`, `subtotal` |
| `cart.cleared` | cart_service | none | `user_id` | none |
| `cart.item_added` | cart_service | none | `user_id` | `product_id`, `quantity` |
| `cart.item_quantity_updated` | cart_service | none | `user_id` | `product_id`, `quantity` |
| `cart.item_removed` | cart_service | none | `user_id` | `product_id` |
| `order.cancelled` | order_service | payment_service, product_catalog_service, notification_service | `order_id` | none |
| `order.created` | order_service | payment_service, product_catalog_service, notification_service | `order_id` | `user_id`, `total_amount`, `currency`, `payment_method`, `items` |
| `order.delivered` | order_service | notification_service | `order_id` | none |
| `order.paid` | order_service | none | `order_id` | none |
| `order.payment_failed` | order_service | product_catalog_service | `order_id` | none |
| `order.processing` | order_service | none | `order_id` | none |
| `order.shipped` | order_service | notification_service | `order_id` | `tracking_number` |
| `payment.completed` | payment_service | order_service, notification_service | `payment_id` | `order_id`, `amount`, `currency`, `method`, `gateway_reference`, `receipt_number` |
| `payment.failed` | payment_service | order_service, notification_service | `payment_id` | `order_id`, `reason` |
| `payment.refunded` | payment_service | notification_service | `payment_id` | `order_id` |
| `product.created` | product_catalog_service | none | `product_id` | `sku` |
| `product.discontinued` | product_catalog_service | cart_service | `product_id` | none |
| `product.price_changed` | product_catalog_service | cart_service | `product_id` | `old_price`, `new_price` |
| `product.stock_changed` | product_catalog_service | cart_service | `product_id` | `delta`, `new_quantity`, `order_id` (optional) |
| `product.updated` | product_catalog_service | none | `product_id` | `status` |
| `stock.reservation_failed` | product_catalog_service | order_service | `product_id` | `order_id`, `unavailable_product_ids` |
| `user.logged_in` | user_management_service | none | `user_id` | none |
| `user.password_reset_completed` | user_management_service | notification_service | `user_id` | none |
| `user.password_reset_requested` | user_management_service | notification_service | `user_id` | `email`, `reset_token` |
| `user.profile_updated` | user_management_service | none | `user_id` | the fields that changed |
| `user.registered` | user_management_service | notification_service | `user_id` | `email`, `provider` (optional) |

## cart.checked_out

The cart was converted into an order and emptied.

```json
{
  "event_type": "cart.checked_out",
  "user_id": "3f1c2b8e-1a2b-4c3d-8e9f-0a1b2c3d4e5f",
  "payload": {
    "item_count": 2,
    "subtotal": "498.00"
  },
  "occurred_at": "2026-12-21T10:15:30.123456+00:00"
}
```

## cart.cleared

All lines were removed.

```json
{
  "event_type": "cart.cleared",
  "user_id": "3f1c2b8e-1a2b-4c3d-8e9f-0a1b2c3d4e5f",
  "payload": {},
  "occurred_at": "2026-12-21T10:15:30.123456+00:00"
}
```

## cart.item_added

quantity is the amount added.

```json
{
  "event_type": "cart.item_added",
  "user_id": "3f1c2b8e-1a2b-4c3d-8e9f-0a1b2c3d4e5f",
  "payload": {
    "product_id": "7d2e4f60-2b3c-4d5e-9f01-1b2c3d4e5f60",
    "quantity": 2
  },
  "occurred_at": "2026-12-21T10:15:30.123456+00:00"
}
```

## cart.item_quantity_updated

quantity is the new line quantity.

```json
{
  "event_type": "cart.item_quantity_updated",
  "user_id": "3f1c2b8e-1a2b-4c3d-8e9f-0a1b2c3d4e5f",
  "payload": {
    "product_id": "7d2e4f60-2b3c-4d5e-9f01-1b2c3d4e5f60",
    "quantity": 3
  },
  "occurred_at": "2026-12-21T10:15:30.123456+00:00"
}
```

## cart.item_removed

A line was removed.

```json
{
  "event_type": "cart.item_removed",
  "user_id": "3f1c2b8e-1a2b-4c3d-8e9f-0a1b2c3d4e5f",
  "payload": {
    "product_id": "7d2e4f60-2b3c-4d5e-9f01-1b2c3d4e5f60"
  },
  "occurred_at": "2026-12-21T10:15:30.123456+00:00"
}
```

## order.cancelled

Cancelled by the customer, an admin, stock reservation failure, or payment timeout. Payment refunds or refuses the charge; Catalog releases stock.

```json
{
  "event_type": "order.cancelled",
  "order_id": "9f406182-4d5e-4f60-b123-3d4e5f607182",
  "payload": {},
  "occurred_at": "2026-12-21T10:15:30.123456+00:00"
}
```

## order.created

Payment charges it, Catalog reserves stock, Notification sends the confirmation.

```json
{
  "event_type": "order.created",
  "order_id": "9f406182-4d5e-4f60-b123-3d4e5f607182",
  "payload": {
    "user_id": "3f1c2b8e-1a2b-4c3d-8e9f-0a1b2c3d4e5f",
    "total_amount": "498.00",
    "currency": "INR",
    "payment_method": "CARD",
    "items": [
      {
        "product_id": "7d2e4f60-2b3c-4d5e-9f01-1b2c3d4e5f60",
        "name": "Smartphone",
        "quantity": 2,
        "price": "249.00"
      }
    ]
  },
  "occurred_at": "2026-12-21T10:15:30.123456+00:00"
}
```

## order.delivered

Delivered.

```json
{
  "event_type": "order.delivered",
  "order_id": "9f406182-4d5e-4f60-b123-3d4e5f607182",
  "payload": {},
  "occurred_at": "2026-12-21T10:15:30.123456+00:00"
}
```

## order.paid

Payment completed.

```json
{
  "event_type": "order.paid",
  "order_id": "9f406182-4d5e-4f60-b123-3d4e5f607182",
  "payload": {},
  "occurred_at": "2026-12-21T10:15:30.123456+00:00"
}
```

## order.payment_failed

Payment failed; Catalog releases stock.

```json
{
  "event_type": "order.payment_failed",
  "order_id": "9f406182-4d5e-4f60-b123-3d4e5f607182",
  "payload": {},
  "occurred_at": "2026-12-21T10:15:30.123456+00:00"
}
```

## order.processing

Fulfilment started (automatic after payment by default).

```json
{
  "event_type": "order.processing",
  "order_id": "9f406182-4d5e-4f60-b123-3d4e5f607182",
  "payload": {},
  "occurred_at": "2026-12-21T10:15:30.123456+00:00"
}
```

## order.shipped

Shipped by an admin.

```json
{
  "event_type": "order.shipped",
  "order_id": "9f406182-4d5e-4f60-b123-3d4e5f607182",
  "payload": {
    "tracking_number": "TRK123456"
  },
  "occurred_at": "2026-12-21T10:15:30.123456+00:00"
}
```

## payment.completed

The charge succeeded. Order moves to PAID; Notification sends the receipt.

```json
{
  "event_type": "payment.completed",
  "payment_id": "a0517293-5e6f-4071-c234-4e5f60718293",
  "payload": {
    "order_id": "9f406182-4d5e-4f60-b123-3d4e5f607182",
    "amount": "498.00",
    "currency": "INR",
    "method": "CARD",
    "gateway_reference": "CARD-1A2B3C4D5E",
    "receipt_number": "RCPT-0A1B2C3D4E5F"
  },
  "occurred_at": "2026-12-21T10:15:30.123456+00:00"
}
```

## payment.failed

Declined, or abandoned by reconciliation. Order moves to PAYMENT_FAILED.

```json
{
  "event_type": "payment.failed",
  "payment_id": "a0517293-5e6f-4071-c234-4e5f60718293",
  "payload": {
    "order_id": "9f406182-4d5e-4f60-b123-3d4e5f607182",
    "reason": "Declined by the payment simulator (test mode)"
  },
  "occurred_at": "2026-12-21T10:15:30.123456+00:00"
}
```

## payment.refunded

Refunded after cancellation (at most once per payment).

```json
{
  "event_type": "payment.refunded",
  "payment_id": "a0517293-5e6f-4071-c234-4e5f60718293",
  "payload": {
    "order_id": "9f406182-4d5e-4f60-b123-3d4e5f607182"
  },
  "occurred_at": "2026-12-21T10:15:30.123456+00:00"
}
```

## product.created

A product was created (DRAFT).

```json
{
  "event_type": "product.created",
  "product_id": "7d2e4f60-2b3c-4d5e-9f01-1b2c3d4e5f60",
  "payload": {
    "sku": "PHN-001"
  },
  "occurred_at": "2026-12-21T10:15:30.123456+00:00"
}
```

## product.discontinued

The product can no longer be bought. Cart flags the line.

```json
{
  "event_type": "product.discontinued",
  "product_id": "7d2e4f60-2b3c-4d5e-9f01-1b2c3d4e5f60",
  "payload": {},
  "occurred_at": "2026-12-21T10:15:30.123456+00:00"
}
```

## product.price_changed

Prices are decimal strings. Cart updates line prices.

```json
{
  "event_type": "product.price_changed",
  "product_id": "7d2e4f60-2b3c-4d5e-9f01-1b2c3d4e5f60",
  "payload": {
    "old_price": "249.00",
    "new_price": "229.00"
  },
  "occurred_at": "2026-12-21T10:15:30.123456+00:00"
}
```

## product.stock_changed

Stock changed by an admin adjustment or by an order's reservation/release (then order_id is present). Cart flags lines that exceed new_quantity.

```json
{
  "event_type": "product.stock_changed",
  "product_id": "7d2e4f60-2b3c-4d5e-9f01-1b2c3d4e5f60",
  "payload": {
    "delta": -2,
    "new_quantity": 3,
    "order_id": "9f406182-4d5e-4f60-b123-3d4e5f607182"
  },
  "occurred_at": "2026-12-21T10:15:30.123456+00:00"
}
```

## product.updated

A product changed (publish, price, stock); carries the resulting status.

```json
{
  "event_type": "product.updated",
  "product_id": "7d2e4f60-2b3c-4d5e-9f01-1b2c3d4e5f60",
  "payload": {
    "status": "ACTIVE"
  },
  "occurred_at": "2026-12-21T10:15:30.123456+00:00"
}
```

## stock.reservation_failed

Not every item of an order could be reserved; nothing was reserved. Keyed by the first unavailable product. Order cancels the order.

```json
{
  "event_type": "stock.reservation_failed",
  "product_id": "7d2e4f60-2b3c-4d5e-9f01-1b2c3d4e5f60",
  "payload": {
    "order_id": "9f406182-4d5e-4f60-b123-3d4e5f607182",
    "unavailable_product_ids": [
      "7d2e4f60-2b3c-4d5e-9f01-1b2c3d4e5f60"
    ]
  },
  "occurred_at": "2026-12-21T10:15:30.123456+00:00"
}
```

## user.logged_in

A sign-in succeeded.

```json
{
  "event_type": "user.logged_in",
  "user_id": "3f1c2b8e-1a2b-4c3d-8e9f-0a1b2c3d4e5f",
  "payload": {},
  "occurred_at": "2026-12-21T10:15:30.123456+00:00"
}
```

## user.password_reset_completed

The password was changed with a reset link; all sessions were revoked.

```json
{
  "event_type": "user.password_reset_completed",
  "user_id": "3f1c2b8e-1a2b-4c3d-8e9f-0a1b2c3d4e5f",
  "payload": {},
  "occurred_at": "2026-12-21T10:15:30.123456+00:00"
}
```

## user.password_reset_requested

Carries the raw single-use reset token so Notification can email the link. Restrict read access to this topic (audit item 14).

```json
{
  "event_type": "user.password_reset_requested",
  "user_id": "3f1c2b8e-1a2b-4c3d-8e9f-0a1b2c3d4e5f",
  "payload": {
    "email": "ana@example.com",
    "reset_token": "Q2hhbmdlTWVQbGVhc2UtZXhhbXBsZS10b2tlbg"
  },
  "occurred_at": "2026-12-21T10:15:30.123456+00:00"
}
```

## user.profile_updated

Profile fields changed; the payload holds exactly the fields that were set.

```json
{
  "event_type": "user.profile_updated",
  "user_id": "3f1c2b8e-1a2b-4c3d-8e9f-0a1b2c3d4e5f",
  "payload": {
    "city": "Pune"
  },
  "occurred_at": "2026-12-21T10:15:30.123456+00:00"
}
```

## user.registered

An account was created (email/password or first social sign-in). Notification sends the welcome email and records the contact. provider is present only for social sign-up (GOOGLE).

```json
{
  "event_type": "user.registered",
  "user_id": "3f1c2b8e-1a2b-4c3d-8e9f-0a1b2c3d4e5f",
  "payload": {
    "email": "ana@example.com",
    "provider": "GOOGLE"
  },
  "occurred_at": "2026-12-21T10:15:30.123456+00:00"
}
```
