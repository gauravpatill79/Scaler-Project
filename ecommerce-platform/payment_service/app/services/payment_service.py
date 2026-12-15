"""
process_payment is idempotent on order_id: Kafka's at-least-once delivery
means `order.created` could be redelivered, and this must not double-charge.
A payment row is written as PENDING before the gateway is called, so a
crash between the gateway call and the status update leaves a durable,
inspectable PENDING record rather than silently losing the attempt. MySQL
is the only write that can fail a request; the Kafka publish after a
status change is best-effort and logged, matching every other service.
"""
from __future__ import annotations

import logging
from decimal import Decimal

from app.domain.enums import PaymentEventType, PaymentMethod, PaymentStatus
from app.domain.exceptions import (
    InvalidPaymentAmountError,
    OrderAlreadyCancelledError,
    PaymentNotFoundError,
    ReceiptNotAvailableError,
    UnsupportedPaymentMethodError,
)
from app.domain.models import Payment
from app.infrastructure.gateways.payment_gateway import PaymentGatewayFactory
from app.infrastructure.messaging.event_publisher import EventPublisher, PaymentEvent
from app.repository.interfaces import PaymentRepository

logger = logging.getLogger(__name__)


class PaymentService:
    def __init__(self, repo: PaymentRepository, gateway_factory: PaymentGatewayFactory, publisher: EventPublisher):
        self._repo = repo
        self._gateways = gateway_factory
        self._publisher = publisher

    def _safe_publish(self, topic: str, event: PaymentEvent) -> None:
        try:
            self._publisher.publish(topic, event)
        except Exception:
            logger.exception("Failed to publish %s event for payment %s", topic, event.payment_id)

    def process_payment(
        self, order_id: str, user_id: str, amount: Decimal, currency: str, method: str
    ) -> Payment:
        if amount <= 0:
            raise InvalidPaymentAmountError(amount)
        try:
            method_enum = PaymentMethod(method)
        except ValueError as exc:
            raise UnsupportedPaymentMethodError(method) from exc

        if self._repo.is_cancelled(order_id):
            raise OrderAlreadyCancelledError(order_id)

        payment = Payment(order_id=order_id, user_id=user_id, amount=amount, currency=currency, method=method_enum)
        # The unique order_id makes this insert the idempotency guard: a
        # redelivered or concurrent order.created loses here and never
        # reaches the gateway.
        if not self._repo.create_pending(payment):
            logger.info("Payment already exists for order %s, skipping re-charge", order_id)
            return self.get_payment_for_order(order_id)

        gateway = self._gateways.get_strategy(method_enum)
        result = gateway.charge(amount, currency, {})

        if not result.success:
            payment.mark_failed(result.failure_reason or "Gateway declined the payment")
            self._repo.compare_and_set_status(payment, PaymentStatus.PENDING)
            self._safe_publish(
                PaymentEventType.PAYMENT_FAILED.value,
                PaymentEvent(
                    PaymentEventType.PAYMENT_FAILED,
                    payment.id,
                    {"order_id": order_id, "reason": payment.failure_reason},
                ),
            )
            return payment

        payment.mark_success(result.gateway_reference)
        self._repo.compare_and_set_status(payment, PaymentStatus.PENDING)

        # handle_order_cancelled records the cancellation before reading the
        # payment. If it read PENDING it left the payment to this worker, and
        # the cancellation is then visible here; if it read SUCCESS it
        # refunds itself. The compare-and-set in _refund lets only one side
        # refund.
        if self._repo.is_cancelled(order_id):
            logger.info("Order %s was cancelled while it was being charged; refunding", order_id)
            self._refund(payment)
            return self.get_payment(payment.id)

        self._safe_publish(
            PaymentEventType.PAYMENT_COMPLETED.value,
            PaymentEvent(
                PaymentEventType.PAYMENT_COMPLETED,
                payment.id,
                {
                    "order_id": order_id,
                    "amount": str(amount),
                    "currency": currency,
                    "method": method_enum.value,
                    "gateway_reference": result.gateway_reference,
                    "receipt_number": payment.receipt_number,
                },
            ),
        )
        return payment

    def handle_order_cancelled(self, order_id: str) -> Payment | None:
        self._repo.record_cancellation(order_id)
        payment = self._repo.find_by_order_id(order_id)
        if payment is None:
            logger.info("Order %s cancelled before payment; a later charge will be refused", order_id)
            return None
        if payment.status == PaymentStatus.PENDING:
            logger.info("Order %s cancelled while its payment is in flight; the charging worker refunds", order_id)
            return payment
        if payment.status == PaymentStatus.SUCCESS:
            self._refund(payment)
            return self.get_payment(payment.id)
        return payment

    def get_payment(self, payment_id: str) -> Payment:
        payment = self._repo.find_by_id(payment_id)
        if payment is None:
            raise PaymentNotFoundError(payment_id)
        return payment

    def get_payment_for_order(self, order_id: str) -> Payment:
        payment = self._repo.find_by_order_id(order_id)
        if payment is None:
            raise PaymentNotFoundError(order_id)
        return payment

    def get_receipt(self, payment_id: str) -> dict:
        payment = self.get_payment(payment_id)
        if payment.status != PaymentStatus.SUCCESS:
            raise ReceiptNotAvailableError(payment_id, payment.status.value)
        return {
            "receipt_number": payment.receipt_number,
            "payment_id": payment.id,
            "order_id": payment.order_id,
            "amount": payment.amount,
            "currency": payment.currency,
            "method": payment.method.value,
            "paid_at": payment.updated_at,
        }

    def refund_payment(self, order_id: str) -> Payment:
        payment = self._repo.find_by_order_id(order_id)
        if payment is None:
            raise PaymentNotFoundError(order_id)
        if payment.status == PaymentStatus.REFUNDED:
            logger.info("Payment for order %s already refunded, skipping", order_id)
            return payment
        self._refund(payment)
        return self.get_payment(payment.id)

    def _refund(self, payment: Payment) -> bool:
        """SUCCESS -> REFUNDED as a compare-and-set, so concurrent callers
        (the charging worker, the cancellation handler, an admin) refund at
        most once. Returns whether this caller performed the refund."""
        gateway_reference = payment.gateway_reference
        payment.mark_refunded()
        if not self._repo.compare_and_set_status(payment, PaymentStatus.SUCCESS):
            logger.info("Payment %s was already refunded by another caller", payment.id)
            return False
        self._gateways.get_strategy(payment.method).refund(gateway_reference, payment.amount, payment.currency)
        self._safe_publish(
            PaymentEventType.PAYMENT_REFUNDED.value,
            PaymentEvent(PaymentEventType.PAYMENT_REFUNDED, payment.id, {"order_id": payment.order_id}),
        )
        return True
