"""Audit item 10: a payment left PENDING by a crashed worker is settled."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.domain.enums import PaymentMethod, PaymentStatus
from app.domain.models import Payment
from app.infrastructure.gateways.payment_gateway import GatewayResult, PaymentGatewayFactory
from app.infrastructure.messaging.event_publisher import InMemoryEventPublisher
from app.services.payment_service import PaymentService
from tests.fakes import InMemoryPaymentRepository


def _stuck(repo, order_id="o1", minutes=15):
    payment = Payment(order_id=order_id, user_id="u1", amount=Decimal("10.00"), method=PaymentMethod.CARD)
    payment.created_at = datetime.now(timezone.utc) - timedelta(minutes=minutes)
    repo.create_pending(payment)
    return payment


class KnowsCharge(PaymentGatewayFactory):
    def get_strategy(self, method):
        base = super().get_strategy(method)

        class Known(type(base)):
            def lookup(self, order_id):
                return GatewayResult(success=True, gateway_reference="CARD-FOUND")
        return Known()


def _topics(publisher):
    return [t for t, _ in publisher.published]


def test_stuck_payment_without_gateway_record_fails_and_publishes():
    repo, publisher = InMemoryPaymentRepository(), InMemoryEventPublisher()
    old, recent = _stuck(repo, "o1"), _stuck(repo, "o2", minutes=2)
    service = PaymentService(repo, PaymentGatewayFactory(), publisher, reconcile_after_minutes=10)

    assert service.reconcile_pending() is not None

    assert repo.find_by_id(old.id).status == PaymentStatus.FAILED
    assert repo.find_by_id(recent.id).status == PaymentStatus.PENDING
    assert _topics(publisher) == ["payment.failed"]
    assert service.reconcile_pending() is None


def test_stuck_payment_the_gateway_charged_completes():
    repo, publisher = InMemoryPaymentRepository(), InMemoryEventPublisher()
    stuck = _stuck(repo)
    PaymentService(repo, KnowsCharge(), publisher, reconcile_after_minutes=10).reconcile_pending()

    settled = repo.find_by_id(stuck.id)
    assert (settled.status, settled.gateway_reference) == (PaymentStatus.SUCCESS, "CARD-FOUND")
    assert _topics(publisher) == ["payment.completed"]


def test_stuck_charged_payment_for_a_cancelled_order_is_refunded():
    repo, publisher = InMemoryPaymentRepository(), InMemoryEventPublisher()
    stuck = _stuck(repo)
    repo.record_cancellation("o1")
    PaymentService(repo, KnowsCharge(), publisher, reconcile_after_minutes=10).reconcile_pending()

    assert repo.find_by_id(stuck.id).status == PaymentStatus.REFUNDED
    assert _topics(publisher) == ["payment.refunded"]


def test_late_charge_after_reconciliation_is_voided():
    repo, publisher = InMemoryPaymentRepository(), InMemoryEventPublisher()
    voided = []

    class Slow(PaymentGatewayFactory):
        def get_strategy(self, method):
            base = super().get_strategy(method)
            outer = self

            class S(type(base)):
                def charge(self, amount, currency, details):
                    # Reconciliation runs while this charge is in flight.
                    outer.service.reconcile_pending()
                    return super().charge(amount, currency, details)

                def refund(self, reference, amount, currency):
                    voided.append(reference)
                    return super().refund(reference, amount, currency)
            return S()

    factory = Slow()
    service = PaymentService(repo, factory, publisher, reconcile_after_minutes=0)
    factory.service = service

    payment = service.process_payment("o1", "u1", Decimal("10.00"), "INR", "CARD")

    assert payment.status == PaymentStatus.FAILED
    assert len(voided) == 1
    assert _topics(publisher) == ["payment.failed"]
