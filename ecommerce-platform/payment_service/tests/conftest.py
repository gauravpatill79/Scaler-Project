from __future__ import annotations

import pytest

from app.infrastructure.gateways.payment_gateway import PaymentGatewayFactory
from app.infrastructure.messaging.event_publisher import InMemoryEventPublisher
from app.services.payment_service import PaymentService
from tests.fakes import InMemoryPaymentRepository


@pytest.fixture
def repo() -> InMemoryPaymentRepository:
    return InMemoryPaymentRepository()


@pytest.fixture
def publisher() -> InMemoryEventPublisher:
    return InMemoryEventPublisher()


@pytest.fixture
def service(repo, publisher) -> PaymentService:
    return PaymentService(repo, PaymentGatewayFactory(), publisher)
