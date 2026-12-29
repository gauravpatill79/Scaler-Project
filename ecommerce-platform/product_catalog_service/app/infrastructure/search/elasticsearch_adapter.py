"""
Adapter pattern: Elasticsearch's query DSL never leaks past this module.
`ProductService` and `ProductSearchService` only see `SearchIndexer` /
`ProductSearchPort` interfaces, so swapping Elasticsearch for OpenSearch or
Algolia later touches only this file.
"""
from __future__ import annotations

import os
from abc import ABC, abstractmethod

from app.domain.models import Product

INDEX_NAME = "products"

# Exact-value fields (status, category_id, ids) must be `keyword`: under
# dynamic mapping they become analysed `text`, and the `term` filters used by
# search would never match ("ACTIVE" is indexed as "active", UUIDs are split
# on hyphens). Specification values are mapped to `text` through a dynamic
# template so `specifications.*` stays searchable with fuzziness.
INDEX_SETTINGS = {
    "mappings": {
        "dynamic_templates": [
            {
                "specification_values": {
                    "path_match": "specifications.*",
                    "mapping": {"type": "text", "fields": {"raw": {"type": "keyword", "ignore_above": 256}}},
                }
            }
        ],
        "properties": {
            "id": {"type": "keyword"},
            "sku": {"type": "keyword"},
            "name": {"type": "text", "fields": {"raw": {"type": "keyword", "ignore_above": 256}}},
            "description": {"type": "text"},
            "price": {"type": "scaled_float", "scaling_factor": 100},
            "currency": {"type": "keyword"},
            "category_id": {"type": "keyword"},
            "status": {"type": "keyword"},
            "in_stock": {"type": "boolean"},
            "image_url": {"type": "keyword", "index": False},
            "specifications": {"type": "object", "dynamic": True},
        },
    }
}


class SearchIndexer(ABC):
    """Write side — keeps the ES index in sync with MySQL."""

    @abstractmethod
    def index(self, product: Product) -> None: ...

    @abstractmethod
    def remove(self, product_id: str) -> None: ...

    def ensure_index(self) -> None:
        """Creates the index with its mapping if absent; no-op for doubles."""
        return None


class ProductSearchPort(ABC):
    """Read side — full-text + faceted search used by the search bar (2.3)."""

    @abstractmethod
    def search(
        self, query: str, category_id: str | None = None, limit: int = 20, offset: int = 0
    ) -> list[dict]: ...


def _to_document(product: Product) -> dict:
    return {
        "id": product.id,
        "sku": product.sku,
        "name": product.name,
        "description": product.description,
        "price": float(product.price),
        "currency": product.currency,
        "category_id": product.category_id,
        "status": product.status.value,
        "in_stock": product.stock_quantity > 0,
        "image_url": product.primary_image_url(),
        "specifications": {s.spec_key: s.spec_value for s in product.specifications},
    }


class ElasticsearchProductIndexer(SearchIndexer):
    def __init__(self, hosts: list[str] | None = None):
        from elasticsearch import Elasticsearch  # lazy import — optional at unit-test time

        self._client = Elasticsearch(hosts or [os.getenv("ELASTICSEARCH_URL", "http://localhost:9200")])

    def ensure_index(self) -> None:
        from elasticsearch import BadRequestError

        if self._client.indices.exists(index=INDEX_NAME):
            return
        try:
            self._client.indices.create(index=INDEX_NAME, **INDEX_SETTINGS)
        except BadRequestError as exc:
            # Another replica created it between the exists check and create.
            if exc.error != "resource_already_exists_exception":
                raise

    def index(self, product: Product) -> None:
        self._client.index(index=INDEX_NAME, id=product.id, document=_to_document(product))

    def remove(self, product_id: str) -> None:
        self._client.delete(index=INDEX_NAME, id=product_id, ignore=[404])


class ElasticsearchProductSearchAdapter(ProductSearchPort):
    def __init__(self, hosts: list[str] | None = None):
        from elasticsearch import Elasticsearch

        self._client = Elasticsearch(hosts or [os.getenv("ELASTICSEARCH_URL", "http://localhost:9200")])

    def search(
        self, query: str, category_id: str | None = None, limit: int = 20, offset: int = 0
    ) -> list[dict]:
        must: list[dict] = [
            {
                "multi_match": {
                    "query": query,
                    "fields": ["name^3", "description", "specifications.*"],
                    "fuzziness": "AUTO",  # typo correction (2.3)
                }
            }
        ]
        filters = [{"term": {"status": "ACTIVE"}}]
        if category_id:
            filters.append({"term": {"category_id": category_id}})

        body = {
            "query": {"bool": {"must": must, "filter": filters}},
            "from": offset,
            "size": limit,
        }
        response = self._client.search(index=INDEX_NAME, body=body)
        return [hit["_source"] for hit in response["hits"]["hits"]]


class InMemorySearchIndexer(SearchIndexer, ProductSearchPort):
    """Test double combining both ports — good enough for unit tests that
    don't need real relevance scoring, just presence/absence checks."""

    def __init__(self):
        self._docs: dict[str, dict] = {}

    def index(self, product: Product) -> None:
        self._docs[product.id] = _to_document(product)

    def remove(self, product_id: str) -> None:
        self._docs.pop(product_id, None)

    def search(
        self, query: str, category_id: str | None = None, limit: int = 20, offset: int = 0
    ) -> list[dict]:
        results = [
            doc
            for doc in self._docs.values()
            if doc["status"] == "ACTIVE" and query.lower() in doc["name"].lower()
            and (category_id is None or doc["category_id"] == category_id)
        ]
        return results[offset: offset + limit]
