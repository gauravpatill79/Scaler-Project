from __future__ import annotations

import time
from decimal import Decimal

from app.domain.enums import PaymentMethod, PaymentStatus
from app.infrastructure.gateways.payment_gateway import PaymentGatewayFactory
from app.infrastructure.messaging.event_publisher import InMemoryEventPublisher
from app.services.payment_service import PaymentService
from tests.fakes import InMemoryPaymentRepository


def test_configured_amount_is_declined_and_publishes_failure():
    publisher = InMemoryEventPublisher()
    service = PaymentService(InMemoryPaymentRepository(), PaymentGatewayFactory({Decimal("666.00")}, 0), publisher)

    payment = service.process_payment("o1", "u1", Decimal("666.00"), "INR", "CARD")

    assert payment.status == PaymentStatus.FAILED
    assert publisher.published[-1][0] == "payment.failed"
    assert publisher.published[-1][1].payload["order_id"] == "o1"


def test_other_amounts_still_succeed():
    factory = PaymentGatewayFactory({Decimal("666.00")}, 0)
    assert factory.get_strategy(PaymentMethod.UPI).charge(Decimal("10.00"), "INR", {}).success


def test_environment_configures_declines_and_latency(monkeypatch):
    monkeypatch.setenv("PAYMENT_SIMULATOR_DECLINE_AMOUNTS", "1.00, 2.50")
    monkeypatch.setenv("PAYMENT_SIMULATOR_LATENCY_MS", "50")
    strategy = PaymentGatewayFactory().get_strategy(PaymentMethod.WALLET)

    started = time.monotonic()
    result = strategy.charge(Decimal("2.50"), "INR", {})

    assert not result.success
    assert time.monotonic() - started >= 0.05


def test_disabled_by_default(monkeypatch):
    monkeypatch.delenv("PAYMENT_SIMULATOR_DECLINE_AMOUNTS", raising=False)
    monkeypatch.delenv("PAYMENT_SIMULATOR_LATENCY_MS", raising=False)
    assert PaymentGatewayFactory().get_strategy(PaymentMethod.CARD).charge(Decimal("666.00"), "INR", {}).success
