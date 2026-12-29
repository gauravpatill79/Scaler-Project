"""
place_order is the checkout orchestrator described in the HLD's Part 3 flow.
Cart Service's price snapshot is treated as provisional, not authoritative —
every item is re-validated against Product Catalog Service at this moment,
since price or availability may have changed since the item was added to
the cart. MySQL remains the only write that can fail a request; the Cart
Service checkout call and the Kafka publish afterward are both best-effort
and logged on failure, matching the pattern used in the earlier services.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone

from app.domain.enums import OrderEventType, OrderStatus
from app.domain.exceptions import (
    ConcurrentOrderUpdateError,
    DuplicateIdempotencyKeyError,
    InvalidOrderStateTransitionError,
    EmptyOrderError,
    OrderNotFoundError,
    ProductNotPurchasableError,
    UnsupportedPaymentMethodError,
)
from app.domain.models import Order, OrderItem, ShippingAddress
from app.infrastructure.clients.cart_client import CartServiceClient
from app.infrastructure.clients.product_catalog_client import ProductCatalogClient
from app.infrastructure.messaging.event_publisher import EventPublisher, OrderEvent
from app.repository.interfaces import OrderRepository

# Kept as a plain string set rather than importing Payment Service's enum —
# the two services stay independently deployable; this is the contract
# Order Service enforces on its side of the boundary.
SUPPORTED_PAYMENT_METHODS = {"CARD", "NET_BANKING", "WALLET", "UPI"}
TERMINAL_STATUSES = {OrderStatus.DELIVERED, OrderStatus.CANCELLED, OrderStatus.PAYMENT_FAILED}

logger = logging.getLogger(__name__)


class OrderService:
    def __init__(
        self,
        repo: OrderRepository,
        cart_client: CartServiceClient,
        product_client: ProductCatalogClient,
        publisher: EventPublisher,
        auto_processing: bool | None = None,
        payment_timeout_minutes: int | None = None,
    ):
        self._repo = repo
        self._cart_client = cart_client
        self._product_client = product_client
        self._publisher = publisher
        # Fulfilment policy: a paid order goes straight to PROCESSING; admins
        # then mark it SHIPPED and DELIVERED.
        self._auto_processing = (
            os.getenv("ORDER_AUTO_PROCESSING", "true").lower() == "true" if auto_processing is None else auto_processing
        )
        self._payment_timeout = timedelta(
            minutes=payment_timeout_minutes
            if payment_timeout_minutes is not None
            else int(os.getenv("ORDER_PAYMENT_TIMEOUT_MINUTES", "30"))
        )

    def _safe_publish(self, topic: str, event: OrderEvent) -> None:
        try:
            self._publisher.publish(topic, event)
        except Exception:
            logger.exception("Failed to publish %s event for order %s", topic, event.order_id)

    def _safe_cart_checkout(self, user_id: str) -> None:
        try:
            self._cart_client.checkout(user_id)
        except Exception:
            logger.exception("Order placed for user %s but Cart Service checkout call failed", user_id)

    def place_order(
        self, user_id: str, address: ShippingAddress, payment_method: str, idempotency_key: str | None = None
    ) -> Order:
        if payment_method not in SUPPORTED_PAYMENT_METHODS:
            raise UnsupportedPaymentMethodError(payment_method)

        if idempotency_key:
            existing = self._repo.find_by_idempotency_key(user_id, idempotency_key)
            if existing is not None:
                return existing

        cart = self._cart_client.get_cart(user_id)
        if not cart.items:
            raise EmptyOrderError(user_id)

        order_items: list[OrderItem] = []
        for cart_item in cart.items:
            product = self._product_client.get_product(cart_item.product_id)
            # Early rejection only: the stock reservation on order.created is
            # the binding check and cancels the order if stock ran out since.
            if not product.is_purchasable or (
                product.stock_quantity is not None and cart_item.quantity > product.stock_quantity
            ):
                raise ProductNotPurchasableError(cart_item.product_id)
            order_items.append(
                OrderItem(
                    product_id=product.product_id,
                    name_snapshot=product.name,
                    price_snapshot=product.price,
                    quantity=cart_item.quantity,
                )
            )

        order = Order(
            user_id=user_id,
            items=order_items,
            address=address,
            payment_method=payment_method,
            idempotency_key=idempotency_key,
        )
        try:
            self._repo.add(order)  # source of truth — if this raises, the request correctly fails
        except DuplicateIdempotencyKeyError:
            # A concurrent request with the same key won; return its order.
            return self._repo.find_by_idempotency_key(user_id, idempotency_key)

        self._safe_cart_checkout(user_id)
        self._safe_publish(
            OrderEventType.ORDER_CREATED.value,
            OrderEvent(
                OrderEventType.ORDER_CREATED,
                order.id,
                {
                    "user_id": user_id,
                    "total_amount": str(order.total()),
                    "currency": order.currency,
                    "payment_method": payment_method,
                    "items": [
                        {
                            "product_id": item.product_id,
                            "name": item.name_snapshot,
                            "quantity": item.quantity,
                            "price": str(item.price_snapshot),
                        }
                        for item in order.items
                    ],
                },
            ),
        )
        return order

    def get_order(self, order_id: str) -> Order:
        order = self._repo.find_by_id(order_id)
        if order is None:
            raise OrderNotFoundError(order_id)
        return order

    def list_orders(self, user_id: str, limit: int = 50, offset: int = 0) -> list[Order]:
        return self._repo.find_by_user(user_id, limit, offset)

    def _transition_and_save(
        self, order: Order, target: OrderStatus, event_type: OrderEventType, extra_payload: dict | None = None
    ) -> Order:
        previous_status = order.status
        order.transition_to(target)
        self._repo.transition(order, previous_status)
        self._safe_publish(
            event_type.value,
            OrderEvent(event_type, order.id, extra_payload or {}),
        )
        return order

    def handle_payment_confirmed(self, order_id: str) -> Order:
        order = self.get_order(order_id)
        if order.status in TERMINAL_STATUSES or order.status in (OrderStatus.PROCESSING, OrderStatus.SHIPPED):
            # Already past payment (a redelivery), or cancelled: Payment
            # Service refunds a charge for a cancelled order itself.
            logger.info("Ignoring payment confirmation for order %s in status %s", order_id, order.status.value)
            return order
        if order.status == OrderStatus.PENDING_PAYMENT:
            order = self._transition_and_save(order, OrderStatus.PAID, OrderEventType.ORDER_PAID)
        # Also reached when a previous delivery stopped between the two
        # transitions, so the order does not stay PAID forever.
        if self._auto_processing and order.status == OrderStatus.PAID:
            order = self._transition_and_save(order, OrderStatus.PROCESSING, OrderEventType.ORDER_PROCESSING)
        return order

    def expire_unpaid_orders(self, limit: int = 100) -> str | None:
        """Cancels orders still awaiting payment after the timeout. The
        resulting order.cancelled releases the stock hold and makes Payment
        refuse, or refund, a late charge. Returns a summary when it did work."""
        cutoff = datetime.now(timezone.utc) - self._payment_timeout
        expired = 0
        for order in self._repo.find_pending_payment_before(cutoff, limit):
            try:
                self._transition_and_save(order, OrderStatus.CANCELLED, OrderEventType.ORDER_CANCELLED)
                expired += 1
            except (ConcurrentOrderUpdateError, InvalidOrderStateTransitionError):
                # Paid or cancelled in the meantime; nothing to expire.
                continue
        return f"cancelled {expired} unpaid orders older than {self._payment_timeout}" if expired else None

    def handle_payment_failed(self, order_id: str) -> Order:
        order = self.get_order(order_id)
        if order.status in TERMINAL_STATUSES:
            logger.info("Ignoring payment failure for order %s in status %s", order_id, order.status.value)
            return order
        return self._transition_and_save(order, OrderStatus.PAYMENT_FAILED, OrderEventType.ORDER_PAYMENT_FAILED)

    def handle_stock_reservation_failed(self, order_id: str) -> Order:
        """The catalog could not reserve every item. Cancelling publishes
        order.cancelled, which makes Payment refund or refuse the charge."""
        order = self.get_order(order_id)
        if order.status in TERMINAL_STATUSES or order.status == OrderStatus.SHIPPED:
            logger.info("Ignoring stock reservation failure for order %s in status %s", order_id, order.status.value)
            return order
        return self._transition_and_save(order, OrderStatus.CANCELLED, OrderEventType.ORDER_CANCELLED)

    def start_processing(self, order_id: str) -> Order:
        order = self.get_order(order_id)
        return self._transition_and_save(order, OrderStatus.PROCESSING, OrderEventType.ORDER_PROCESSING)

    def mark_shipped(self, order_id: str, tracking_number: str) -> Order:
        order = self.get_order(order_id)
        order.attach_tracking_number(tracking_number)
        return self._transition_and_save(
            order, OrderStatus.SHIPPED, OrderEventType.ORDER_SHIPPED, {"tracking_number": tracking_number}
        )

    def mark_delivered(self, order_id: str) -> Order:
        order = self.get_order(order_id)
        return self._transition_and_save(order, OrderStatus.DELIVERED, OrderEventType.ORDER_DELIVERED)

    def cancel_order(self, order_id: str) -> Order:
        order = self.get_order(order_id)
        return self._transition_and_save(order, OrderStatus.CANCELLED, OrderEventType.ORDER_CANCELLED)
