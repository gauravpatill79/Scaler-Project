"""Reserves stock when an order is created and returns it when the order is
cancelled or its payment fails (HLD flow 3: Order publishes, catalog and
payment react). MySQL is the source of truth: the reservation commits first,
and search re-indexing and stock events are best-effort afterwards."""
from __future__ import annotations

import logging

from app.domain.enums import HoldStatus, ProductEventType
from app.domain.models import ReservationOutcome
from app.infrastructure.messaging.event_publisher import EventPublisher, ProductEvent
from app.infrastructure.search.elasticsearch_adapter import SearchIndexer
from app.repository.interfaces import ProductRepository, StockReservationRepository

logger = logging.getLogger(__name__)


class StockReservationService:
    def __init__(
        self,
        reservations: StockReservationRepository,
        products: ProductRepository,
        indexer: SearchIndexer,
        publisher: EventPublisher,
    ):
        self._reservations = reservations
        self._products = products
        self._indexer = indexer
        self._publisher = publisher

    def handle_order_created(self, event: dict) -> ReservationOutcome:
        order_id = event["order_id"]
        quantities: dict[str, int] = {}
        for item in event["payload"]["items"]:
            quantities[item["product_id"]] = quantities.get(item["product_id"], 0) + int(item["quantity"])

        outcome = self._reservations.reserve(order_id, quantities)
        if not outcome.changed:
            logger.info("Order %s already has a %s stock hold; skipping", order_id, outcome.status.value)
            return outcome

        if outcome.status == HoldStatus.FAILED:
            unavailable = list(outcome.unavailable_product_ids)
            self._safe_publish(
                ProductEventType.STOCK_RESERVATION_FAILED.value,
                ProductEvent(
                    ProductEventType.STOCK_RESERVATION_FAILED,
                    unavailable[0],
                    {"order_id": order_id, "unavailable_product_ids": unavailable},
                ),
            )
            return outcome

        self._announce(order_id, {pid: -q for pid, q in outcome.quantities.items()})
        return outcome

    def handle_order_released(self, order_id: str) -> ReservationOutcome:
        outcome = self._reservations.release(order_id)
        if outcome.changed:
            self._announce(order_id, outcome.quantities)
        return outcome

    def _announce(self, order_id: str, deltas: dict[str, int]) -> None:
        for product_id, delta in sorted(deltas.items()):
            product = self._products.find_by_id(product_id)
            if product is None:
                continue
            try:
                self._indexer.index(product)
            except Exception:
                logger.exception("Failed to re-index product %s after stock change", product_id)
            self._safe_publish(
                ProductEventType.PRODUCT_STOCK_CHANGED.value,
                ProductEvent(
                    ProductEventType.PRODUCT_STOCK_CHANGED,
                    product_id,
                    {"delta": delta, "new_quantity": product.stock_quantity, "order_id": order_id},
                ),
            )

    def _safe_publish(self, topic: str, event: ProductEvent) -> None:
        try:
            self._publisher.publish(topic, event)
        except Exception:
            logger.exception("Failed to publish %s for product %s", topic, event.product_id)
