"""
ProductService owns the "dual write" — every mutation writes to MySQL
(source of truth) first. Once that commit succeeds, the request is
considered successful: Elasticsearch indexing and Kafka publishing are
best-effort side effects, wrapped so a failure in either NEVER rolls back
or fails a request that already has a durable, correct MySQL row. Each
failure is logged with enough context (product id, operation) for a
reconciliation job or on-call engineer to replay it — favouring MySQL as
the sole authority over strict dual-write consistency.
"""
from __future__ import annotations

import logging
from decimal import Decimal

from app.domain.builders import ProductBuilder
from app.domain.enums import ProductEventType
from app.domain.exceptions import DuplicateSkuError, InsufficientStockError, InvalidPriceError, ProductNotFoundError
from app.domain.models import Product
from app.infrastructure.messaging.event_publisher import EventPublisher, ProductEvent
from app.infrastructure.search.elasticsearch_adapter import SearchIndexer
from app.repository.interfaces import ProductRepository

logger = logging.getLogger(__name__)


class ProductService:
    def __init__(self, repo: ProductRepository, indexer: SearchIndexer, publisher: EventPublisher):
        self._repo = repo
        self._indexer = indexer
        self._publisher = publisher

    # ---- best-effort side effects: MySQL is already committed by the time
    # these run, so a failure here is logged and swallowed, never raised ----

    def _safe_index(self, product: Product) -> None:
        try:
            self._indexer.index(product)
        except Exception:
            logger.exception("Failed to index product %s in search — MySQL write already committed", product.id)

    def _safe_remove_from_index(self, product_id: str) -> None:
        try:
            self._indexer.remove(product_id)
        except Exception:
            logger.exception("Failed to remove product %s from search index", product_id)

    def _safe_publish(self, topic: str, event: ProductEvent) -> None:
        try:
            self._publisher.publish(topic, event)
        except Exception:
            logger.exception("Failed to publish %s event for product %s", topic, event.product_id)

    def create_product(
        self,
        sku: str,
        name: str,
        price: Decimal,
        category_id: str,
        description: str = "",
        image_urls: list[str] | None = None,
        specifications: dict[str, str] | None = None,
    ) -> Product:
        # Fast path only; the unique SKU constraint behind repo.add is what
        # prevents duplicates under concurrency.
        if self._repo.exists_by_sku(sku):
            raise DuplicateSkuError(sku)

        builder = ProductBuilder().with_basic_info(sku, name, price, description).with_category(category_id)
        if image_urls:
            builder = builder.with_images(image_urls)
        if specifications:
            builder = builder.with_specifications(specifications)
        product = builder.build()

        self._repo.add(product)  # source of truth — if this raises, the request correctly fails
        self._safe_index(product)
        self._safe_publish(
            ProductEventType.PRODUCT_CREATED.value,
            ProductEvent(ProductEventType.PRODUCT_CREATED, product.id, {"sku": product.sku}),
        )
        return product

    def get_product(self, product_id: str) -> Product:
        product = self._repo.find_by_id(product_id)
        if product is None:
            raise ProductNotFoundError(product_id)
        return product

    def list_by_category(self, category_id: str, limit: int = 50, offset: int = 0) -> list[Product]:
        return self._repo.find_by_category(category_id, limit, offset)

    def update_price(self, product_id: str, new_price: Decimal) -> Product:
        if new_price <= 0:
            raise InvalidPriceError(new_price)
        old_price = self.get_product(product_id).price
        if not self._repo.update_price(product_id, new_price):
            raise ProductNotFoundError(product_id)
        product = self._reindex_and_announce(product_id)

        self._safe_publish(
            ProductEventType.PRODUCT_PRICE_CHANGED.value,
            ProductEvent(
                ProductEventType.PRODUCT_PRICE_CHANGED,
                product.id,
                {"old_price": str(old_price), "new_price": str(new_price)},
            ),
        )
        return product

    def adjust_stock(self, product_id: str, delta: int) -> Product:
        """Administrative restock or correction. Order-driven stock changes
        go through stock reservation, not this method."""
        if not self._repo.adjust_stock(product_id, delta):
            current = self.get_product(product_id)
            raise InsufficientStockError(product_id, requested=abs(delta), available=current.stock_quantity)
        product = self._reindex_and_announce(product_id)

        self._safe_publish(
            ProductEventType.PRODUCT_STOCK_CHANGED.value,
            ProductEvent(
                ProductEventType.PRODUCT_STOCK_CHANGED,
                product.id,
                {"delta": delta, "new_quantity": product.stock_quantity},
            ),
        )
        return product

    def publish_product(self, product_id: str) -> Product:
        if not self._repo.publish(product_id):
            raise ProductNotFoundError(product_id)
        return self._reindex_and_announce(product_id)

    def discontinue_product(self, product_id: str) -> Product:
        if not self._repo.discontinue(product_id):
            raise ProductNotFoundError(product_id)
        product = self.get_product(product_id)
        self._safe_remove_from_index(product.id)
        self._safe_publish(
            ProductEventType.PRODUCT_DISCONTINUED.value,
            ProductEvent(ProductEventType.PRODUCT_DISCONTINUED, product.id, {}),
        )
        return product

    def _reindex_and_announce(self, product_id: str) -> Product:
        # Re-read after the atomic write so the index and the response show
        # committed state, including changes made concurrently by others.
        product = self.get_product(product_id)
        self._safe_index(product)
        self._safe_publish(
            ProductEventType.PRODUCT_UPDATED.value,
            ProductEvent(ProductEventType.PRODUCT_UPDATED, product.id, {"status": product.status.value}),
        )
        return product
