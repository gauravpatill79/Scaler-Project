"""Producer and consumer side of the payment service's event contracts."""
from __future__ import annotations

import json
from decimal import Decimal

from app.domain.enums import PaymentStatus
from app.infrastructure.gateways.payment_gateway import PaymentGatewayFactory
from app.infrastructure.messaging.event_consumer import KafkaOrderEventConsumer
from app.infrastructure.messaging.event_publisher import InMemoryEventPublisher
from app.services.payment_service import PaymentService
from tests.contracts import assert_conforms, example, topics_consumed_by, topics_published_by
from tests.fakes import InMemoryPaymentRepository


def test_every_published_event_matches_its_contract():
    publisher = InMemoryEventPublisher()
    service = PaymentService(InMemoryPaymentRepository(), PaymentGatewayFactory({Decimal("13.00")}, 0), publisher)
    service.process_payment("o1", "u1", Decimal("10.00"), "INR", "CARD")
    service.handle_order_cancelled("o1")
    service.process_payment("o2", "u1", Decimal("13.00"), "INR", "UPI")

    seen = set()
    for topic, event in publisher.published:
        assert_conforms(json.loads(event.to_json()), topic)
        seen.add(topic)
    assert seen == topics_published_by("payment_service")


def test_consumes_order_events_from_their_contracts(repo, service):
    handle = KafkaOrderEventConsumer(service)._handle_message
    assert topics_consumed_by("payment_service") == {"order.created", "order.cancelled"}
    created = example("order.created")

    handle("order.created", created)
    payment = repo.find_by_order_id(created["order_id"])
    assert (payment.status, payment.amount, payment.user_id) == (
        PaymentStatus.SUCCESS, Decimal(created["payload"]["total_amount"]), created["payload"]["user_id"])

    handle("order.cancelled", example("order.cancelled"))
    assert repo.find_by_order_id(created["order_id"]).status == PaymentStatus.REFUNDED
