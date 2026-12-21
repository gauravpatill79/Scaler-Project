"""Producer and consumer side of the catalog's event contracts."""
from __future__ import annotations

import json
from decimal import Decimal

from app.domain.models import Product
from app.infrastructure.messaging.event_consumer import KafkaStockEventConsumer
from tests.contracts import assert_conforms, example, topics_consumed_by, topics_published_by


def test_every_published_event_matches_its_contract(products, reservations, make_product, publisher):
    a = make_product(stock=5)
    b = make_product(stock=1)
    products.update_price(a.id, Decimal("90.00"))
    products.discontinue_product(b.id)
    created = {"order_id": "o1", "payload": {"items": [{"product_id": a.id, "quantity": 1}]}}
    reservations.handle_order_created(created)
    failed = {"order_id": "o2", "payload": {"items": [{"product_id": a.id, "quantity": 99}]}}
    reservations.handle_order_created(failed)

    seen = set()
    for topic, event in publisher.published:
        assert_conforms(json.loads(event.to_json()), topic)
        seen.add(topic)
    assert seen == topics_published_by("product_catalog_service")


def _fixture_product(catalog):
    product_id = example("order.created")["payload"]["items"][0]["product_id"]
    catalog.add(Product(id=product_id, sku="FIX-1", name="Smartphone", price=Decimal("249.00"), category_id="c1"))
    catalog.adjust_stock(product_id, 5)
    catalog.publish(product_id)
    return product_id


def test_consumes_order_events_from_their_contracts(catalog, reservations):
    product_id = _fixture_product(catalog)
    handle = KafkaStockEventConsumer(reservations)._handle_message
    assert set(topics_consumed_by("product_catalog_service")) == {
        "order.created", "order.cancelled", "order.payment_failed"}

    handle("order.created", example("order.created"))
    assert catalog.find_by_id(product_id).stock_quantity == 3
    handle("order.cancelled", example("order.cancelled"))
    assert catalog.find_by_id(product_id).stock_quantity == 5

    handle("order.payment_failed", example("order.payment_failed"))
    assert catalog.find_by_id(product_id).stock_quantity == 5
