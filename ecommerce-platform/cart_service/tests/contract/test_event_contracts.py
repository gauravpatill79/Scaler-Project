"""Producer and consumer side of the cart's event contracts."""
from __future__ import annotations

import json
from decimal import Decimal

from app.infrastructure.clients.product_catalog_client import ProductSnapshot
from app.infrastructure.messaging.event_consumer import KafkaProductEventConsumer
from tests.contracts import assert_conforms, example, topics_consumed_by, topics_published_by


def test_every_published_event_matches_its_contract(service, publisher):
    service.add_item("u1", "p1", 2)
    service.add_item("u1", "p2", 1)
    service.update_quantity("u1", "p1", 3)
    service.remove_item("u1", "p2")
    service.mark_checked_out("u1")
    service.add_item("u1", "p1", 1)
    service.clear_cart("u1")

    seen = set()
    for topic, event in publisher.published:
        assert_conforms(json.loads(event.to_json()), topic)
        seen.add(topic)
    assert seen == topics_published_by("cart_service")


def test_consumes_product_events_from_their_contracts(service, catalog):
    product_id = example("product.price_changed")["product_id"]
    catalog.register(ProductSnapshot(product_id, "Smartphone", Decimal("249.00"), "INR", True, stock_quantity=10))
    service.add_item("u1", product_id, 4)
    handle = KafkaProductEventConsumer(service)._handle_message
    assert topics_consumed_by("cart_service") == {"product.price_changed", "product.discontinued",
                                                  "product.stock_changed"}

    handle("product.price_changed", example("product.price_changed"))
    handle("product.stock_changed", example("product.stock_changed"))
    line = service.get_cart("u1").items[0]
    assert (line.price_snapshot, line.unavailable_reason) == (Decimal("229.00"), "only 3 in stock")

    handle("product.discontinued", example("product.discontinued"))
    assert service.get_cart("u1").items[0].unavailable_reason == "discontinued"
