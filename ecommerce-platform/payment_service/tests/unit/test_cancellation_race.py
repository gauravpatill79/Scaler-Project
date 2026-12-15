"""Regression tests for audit finding C2 (charge after cancel) and change C.

Invariant: once an order is cancelled, no payment for it ends in SUCCESS,
and no payment is refunded twice."""
from __future__ import annotations

import random
import threading
import time
from decimal import Decimal

import pytest

from app.domain.enums import PaymentStatus
from app.domain.exceptions import OrderAlreadyCancelledError
from app.infrastructure.gateways.payment_gateway import GatewayResult, PaymentGatewayFactory
from app.infrastructure.messaging.event_publisher import InMemoryEventPublisher
from app.services.payment_service import PaymentService
from tests.fakes import InMemoryPaymentRepository


def _pay(service, order_id="o1"):
    return service.process_payment(order_id, "u1", Decimal("10.00"), "INR", "CARD")


def _topics(publisher):
    return [topic for topic, _ in publisher.published]


def test_cancel_before_charge_refuses_the_charge(service, repo, publisher):
    assert service.handle_order_cancelled("o1") is None

    with pytest.raises(OrderAlreadyCancelledError):
        _pay(service)

    assert repo.find_by_order_id("o1") is None
    assert _topics(publisher) == []


def test_cancel_after_charge_refunds(service, publisher):
    _pay(service)

    payment = service.handle_order_cancelled("o1")

    assert payment.status == PaymentStatus.REFUNDED
    assert _topics(publisher) == ["payment.completed", "payment.refunded"]


def test_cancel_during_charge_is_refunded_by_the_charging_worker(repo, publisher):
    holder = {}

    class CancelMidCharge(PaymentGatewayFactory):
        def get_strategy(self, method):
            strategy = super().get_strategy(method)
            outer = holder

            class Wrapped(type(strategy)):
                def charge(self, amount, currency, details):
                    # The cancellation handler runs while the charge is in
                    # flight and sees the payment as PENDING.
                    outer["seen"] = outer["service"].handle_order_cancelled("o1")
                    return super().charge(amount, currency, details)

            return Wrapped()

    service = PaymentService(repo, CancelMidCharge(), publisher)
    holder["service"] = service

    payment = _pay(service)

    assert holder["seen"].status == PaymentStatus.PENDING
    assert payment.status == PaymentStatus.REFUNDED
    assert _topics(publisher) == ["payment.refunded"]


def test_redelivered_order_created_charges_once(service, repo):
    first = _pay(service)
    second = _pay(service)

    assert first.id == second.id
    charges = [a for a in repo.audit if a[2] == "SUCCESS"]
    assert len(charges) == 1


def test_refund_is_performed_once_when_requested_twice(service, publisher):
    _pay(service)
    service.handle_order_cancelled("o1")
    service.handle_order_cancelled("o1")
    service.refund_payment("o1")

    assert _topics(publisher).count("payment.refunded") == 1


class _SlowGateway(PaymentGatewayFactory):
    def get_strategy(self, method):
        base = super().get_strategy(method)

        class Slow(type(base)):
            def charge(self, amount, currency, details) -> GatewayResult:
                time.sleep(random.uniform(0, 0.004))
                return super().charge(amount, currency, details)

        return Slow()


def test_concurrent_charge_and_cancel_never_leaves_a_cancelled_order_charged():
    random.seed(7)
    repo = InMemoryPaymentRepository()
    publisher = InMemoryEventPublisher()
    service = PaymentService(repo, _SlowGateway(), publisher)
    orders = [f"order-{i}" for i in range(200)]

    def charge(order_id):
        time.sleep(random.uniform(0, 0.003))
        try:
            service.process_payment(order_id, "u", Decimal("5.00"), "INR", "UPI")
        except OrderAlreadyCancelledError:
            pass

    def cancel(order_id):
        time.sleep(random.uniform(0, 0.003))
        service.handle_order_cancelled(order_id)

    threads = [threading.Thread(target=fn, args=(o,)) for o in orders for fn in (charge, cancel)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    for order_id in orders:
        payment = repo.find_by_order_id(order_id)
        assert payment is None or payment.status == PaymentStatus.REFUNDED, (order_id, payment)
    refunded = [e.payload["order_id"] for t, e in publisher.published if t == "payment.refunded"]
    assert len(refunded) == len(set(refunded))
