#!/bin/bash
# Topics are created explicitly (auto-creation is disabled on the broker) so
# partition counts are deliberate and a typo in a producer fails loudly.
set -euo pipefail
BOOTSTRAP="${KAFKA_BOOTSTRAP:-kafka:19092}"
PARTITIONS="${KAFKA_TOPIC_PARTITIONS:-3}"
TOPICS=(
  user.registered user.profile_updated user.logged_in
  user.password_reset_requested user.password_reset_completed
  product.created product.updated product.price_changed product.stock_changed product.discontinued
  stock.reservation_failed
  cart.item_added cart.item_removed cart.item_quantity_updated cart.cleared cart.checked_out
  order.created order.paid order.processing order.shipped order.delivered order.cancelled order.payment_failed
  payment.completed payment.failed payment.refunded
  # Dead-letter topics, one per consumer group (see consumer_loop.py).
  dlq.order-service-payment-consumer dlq.payment-service-order-consumer
  dlq.product-catalog-stock-consumer dlq.notification-service-consumer
  dlq.cart-service-product-consumer
)
for topic in "${TOPICS[@]}"; do
  /opt/kafka/bin/kafka-topics.sh --bootstrap-server "$BOOTSTRAP" --create --if-not-exists \
    --topic "$topic" --partitions "$PARTITIONS" --replication-factor 1
done
/opt/kafka/bin/kafka-topics.sh --bootstrap-server "$BOOTSTRAP" --list
