"""Carts are owner-only; checkout and cross-user reads accept only an
internal service token."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import jwt
import pytest
from fastapi.testclient import TestClient

from app.api import dependencies
from app.main import app

SECRET = "unit-test-secret-at-least-32-bytes-long"


def token(sub: str, role: str = "CUSTOMER") -> dict:
    claims = {"iss": "ecommerce-user-management", "sub": sub, "role": role, "status": "ACTIVE",
              "exp": datetime.now(timezone.utc) + timedelta(minutes=5)}
    return {"Authorization": "Bearer " + jwt.encode(claims, SECRET, algorithm="HS256")}


ADMIN = token("admin-1", "ADMIN")


INTERNAL = "internal-test-secret-at-least-32-bytes!"


def service_token(secret: str = INTERNAL, role: str = "SERVICE") -> dict:
    claims = {"iss": "ecommerce-internal", "sub": "order-service", "role": role,
              "exp": datetime.now(timezone.utc) + timedelta(seconds=60)}
    return {"Authorization": "Bearer " + jwt.encode(claims, secret, algorithm="HS256")}


@pytest.fixture
def client(service, monkeypatch):
    monkeypatch.setenv("JWT_SECRET", SECRET)
    monkeypatch.setenv("INTERNAL_JWT_SECRET", INTERNAL)
    app.dependency_overrides[dependencies.get_cart_service] = lambda: service
    service.add_item("u1", "p1", 1)
    yield TestClient(app)
    app.dependency_overrides.clear()


OWNER_ROUTES = [
    ("GET", "/api/v1/carts/u1", None),
    ("POST", "/api/v1/carts/u1/items", {"product_id": "p2", "quantity": 1}),
    ("PATCH", "/api/v1/carts/u1/items/p1", {"quantity": 2}),
    ("DELETE", "/api/v1/carts/u1/items/p1", None),
    ("DELETE", "/api/v1/carts/u1", None),
]


@pytest.mark.parametrize("method,path,body", OWNER_ROUTES)
def test_owner_routes(client, method, path, body):
    assert client.request(method, path, json=body).status_code == 401
    assert client.request(method, path, json=body, headers=token("u2")).status_code == 403
    assert client.request(method, path, json=body, headers=ADMIN).status_code == 403
    assert client.request(method, path, json=body, headers=token("u1")).status_code in (200, 201)


def test_checkout_accepts_only_a_service_token(client):
    url = "/api/v1/carts/u1/checkout"
    assert client.post(url).status_code == 401
    assert client.post(url, headers=token("u1")).status_code == 403
    assert client.post(url, headers=ADMIN).status_code == 403
    assert client.post(url, headers=service_token(secret=SECRET)).status_code == 401
    assert client.post(url, headers=service_token(role="ADMIN")).status_code == 401
    assert client.post(url, headers=service_token()).status_code == 200


def test_service_can_read_any_cart(client):
    assert client.get("/api/v1/carts/u1", headers=service_token()).status_code == 200
