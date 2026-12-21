"""Search against a real Elasticsearch (audit item 22): the explicit mapping
makes the status and category filters match, and fuzzy matching corrects
typos. Uses a throwaway index (ELASTICSEARCH_URL, default localhost:9200)."""
from __future__ import annotations

import os
import uuid
from decimal import Decimal

import pytest

from app.domain.enums import ProductStatus
from app.domain.models import Product, ProductSpecification
from app.infrastructure.search import elasticsearch_adapter
from app.infrastructure.search.elasticsearch_adapter import (
    ElasticsearchProductIndexer,
    ElasticsearchProductSearchAdapter,
)

pytestmark = pytest.mark.integration


@pytest.fixture
def search(monkeypatch):
    monkeypatch.setenv("ELASTICSEARCH_URL", os.getenv("ELASTICSEARCH_URL", "http://localhost:9200"))
    monkeypatch.setattr(elasticsearch_adapter, "INDEX_NAME", f"products-it-{uuid.uuid4().hex[:8]}")
    indexer = ElasticsearchProductIndexer()
    indexer.ensure_index()
    indexer.ensure_index()
    yield indexer, ElasticsearchProductSearchAdapter()
    indexer._client.indices.delete(index=elasticsearch_adapter.INDEX_NAME)


def _product(name, category, status=ProductStatus.ACTIVE, colour="black"):
    p = Product(sku=uuid.uuid4().hex[:8], name=name, price=Decimal("10.00"), category_id=category, status=status,
                stock_quantity=3)
    p.specifications = [ProductSpecification(p.id, "colour", colour)]
    return p


def _ids(results):
    return {r["id"] for r in results}


def test_mapping_typos_and_filters(search):
    indexer, port = search
    phones, cases = str(uuid.uuid4()), str(uuid.uuid4())
    phone = _product("Smartphone Pro", phones)
    case = _product("Smartphone Case", cases, colour="teal")
    draft = _product("Smartphone Draft", phones, status=ProductStatus.DRAFT)
    for p in (phone, case, draft):
        indexer.index(p)
    indexer._client.indices.refresh(index=elasticsearch_adapter.INDEX_NAME)

    mapping = indexer._client.indices.get_mapping(index=elasticsearch_adapter.INDEX_NAME)
    properties = next(iter(mapping.body.values()))["mappings"]["properties"]
    assert properties["status"]["type"] == "keyword" and properties["category_id"]["type"] == "keyword"

    assert _ids(port.search("smartphnoe")) == {phone.id, case.id}
    assert _ids(port.search("smartphone", category_id=phones)) == {phone.id}
    assert _ids(port.search("teel")) == {case.id}
