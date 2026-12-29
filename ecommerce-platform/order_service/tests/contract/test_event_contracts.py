"""Producer and consumer side of the order service's event contracts."""
from __future__ import annotations

import json
from decimal import Decimal

from app.domain.enums import OrderStatus
from app.domain.models import Order, OrderItem
from app.infrastructure.clients.cart_client import CartItemSnapshot, CartSnapshot
from app.infrastructure.messaging.event_consumer import KafkaPaymentEventConsumer
from app.services.order_service import OrderService
from tests.conftest import ADDRESS
from tests.contracts import assert_conforms, example, topics_consumed_by, topics_published_by


def _refill(cart):
    cart.register(CartSnapshot("u1", [CartItemSnapshot("p1", 1)]))


def test_every_published_event_matches_its_contract(repo, cart, catalog, publisher):
    service = OrderService(repo, cart, catalog, publisher, auto_processing=True)
    shipped = service.place_order("u1", ADDRESS, "CARD")
    service.handle_payment_confirmed(shipped.id)
    service.mark_shipped(shipped.id, "TRK1")
    service.mark_delivered(shipped.id)
    _refill(cart)
    service.cancel_order(service.place_order("u1", ADDRESS, "UPI").id)
    _refill(cart)
    service.handle_payment_failed(service.place_order("u1", ADDRESS, "WALLET").id)

    seen = set()
    for topic, event in publisher.published:
        assert_conforms(json.loads(event.to_json()), topic)
        seen.add(topic)
    assert seen == topics_published_by("order_service")


def _fixture_order(repo) -> str:
    order_id = example("payment.completed")["payload"]["order_id"]
    repo.add(Order(id=order_id, user_id="u1", items=[OrderItem("p1", "Phone", Decimal("10.00"), 1)],
                   address=ADDRESS, payment_method="CARD"))
    return order_id


def test_consumes_payment_and_stock_events_from_their_contracts(repo, cart, catalog, publisher):
    service = OrderService(repo, cart, catalog, publisher, auto_processing=True)
    handle = KafkaPaymentEventConsumer(service)._handle_message
    assert topics_consumed_by("order_service") == {"payment.completed", "payment.failed", "stock.reservation_failed"}
    order_id = _fixture_order(repo)

    handle("payment.completed", example("payment.completed"))
    assert repo.find_by_id(order_id).status == OrderStatus.PROCESSING
    handle("stock.reservation_failed", example("stock.reservation_failed"))
    assert repo.find_by_id(order_id).status == OrderStatus.CANCELLED


def test_consumes_payment_failed_from_its_contract(repo, cart, catalog, publisher):
    service = OrderService(repo, cart, catalog, publisher)
    order_id = _fixture_order(repo)
    KafkaPaymentEventConsumer(service)._handle_message("payment.failed", example("payment.failed"))
    assert repo.find_by_id(order_id).status == OrderStatus.PAYMENT_FAILED
