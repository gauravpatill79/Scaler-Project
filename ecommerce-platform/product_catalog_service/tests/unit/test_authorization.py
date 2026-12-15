"""Catalog writes require the admin role; browsing and search are public."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import jwt
import pytest
from fastapi.testclient import TestClient

from app.api import dependencies
from app.infrastructure.search.elasticsearch_adapter import InMemorySearchIndexer
from app.main import app
from app.services.category_service import CategoryService
from app.services.search_service import ProductSearchService

SECRET = "unit-test-secret-at-least-32-bytes-long"


def token(sub: str, role: str = "CUSTOMER") -> dict:
    claims = {"iss": "ecommerce-user-management", "sub": sub, "role": role, "status": "ACTIVE",
              "exp": datetime.now(timezone.utc) + timedelta(minutes=5)}
    return {"Authorization": "Bearer " + jwt.encode(claims, SECRET, algorithm="HS256")}


ADMIN = token("admin-1", "ADMIN")



@pytest.fixture
def client(catalog, products, make_product, monkeypatch):
    monkeypatch.setenv("JWT_SECRET", SECRET)
    app.dependency_overrides.update({
        dependencies.get_product_service: lambda: products,
        dependencies.get_category_service: lambda: CategoryService(catalog),
        dependencies.get_search_service: lambda: ProductSearchService(InMemorySearchIndexer()),
    })
    yield TestClient(app), make_product(stock=3).id
    app.dependency_overrides.clear()


ADMIN_ROUTES = [
    ("POST", "/api/v1/products", {"sku": "NEW-1", "name": "N", "price": "5.00", "category_id": "c1"}),
    ("PATCH", "/api/v1/products/{pid}/price", {"price": "9.00"}),
    ("PATCH", "/api/v1/products/{pid}/stock", {"delta": 1}),
    ("POST", "/api/v1/products/{pid}/publish", None),
    ("POST", "/api/v1/products/{pid}/discontinue", None),
    ("POST", "/api/v1/categories", {"name": "Laptops"}),
]


@pytest.mark.parametrize("method,path,body", ADMIN_ROUTES)
def test_admin_routes(client, method, path, body):
    c, pid = client
    url = path.format(pid=pid)
    assert c.request(method, url, json=body).status_code == 401
    assert c.request(method, url, json=body, headers=token("customer-1")).status_code == 403
    assert c.request(method, url, json=body, headers=ADMIN).status_code in (200, 201)


def test_public_reads_need_no_token(client):
    c, pid = client
    assert c.get(f"/api/v1/products/{pid}").status_code == 200
    assert c.get("/api/v1/categories/c1/products").status_code == 200
    assert c.get("/api/v1/search", params={"q": "phone"}).status_code == 200
