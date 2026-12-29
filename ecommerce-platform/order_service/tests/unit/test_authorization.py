"""Orders are visible to their owner and admins; fulfilment is admin-only;
customers may cancel their own order while the state machine allows it."""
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


ADDRESS = {"line1": "1 Test Street", "city": "Pune", "state": "MH", "postal_code": "411001", "country": "IN"}


@pytest.fixture
def client(service, monkeypatch):
    monkeypatch.setenv("JWT_SECRET", SECRET)
    app.dependency_overrides[dependencies.get_order_service] = lambda: service
    c = TestClient(app)
    order = c.post("/api/v1/users/u1/orders", json={"address": ADDRESS, "payment_method": "CARD"}, headers=token("u1"))
    assert order.status_code == 201
    yield c, order.json()["id"]
    app.dependency_overrides.clear()


def test_place_order_is_owner_only(client):
    c, _ = client
    body = {"address": ADDRESS, "payment_method": "CARD"}
    assert c.post("/api/v1/users/u1/orders", json=body).status_code == 401
    assert c.post("/api/v1/users/u1/orders", json=body, headers=token("u2")).status_code == 403
    assert c.post("/api/v1/users/u1/orders", json=body, headers=ADMIN).status_code == 403


READ_ROUTES = ["/api/v1/orders/{oid}", "/api/v1/orders/{oid}/tracking", "/api/v1/users/u1/orders"]


@pytest.mark.parametrize("path", READ_ROUTES)
def test_reads_are_owner_or_admin(client, path):
    c, oid = client
    url = path.format(oid=oid)
    assert c.get(url).status_code == 401
    assert c.get(url, headers=token("u2")).status_code == 403
    assert c.get(url, headers=token("u1")).status_code == 200
    assert c.get(url, headers=ADMIN).status_code == 200


def test_fulfilment_is_admin_only(client, service):
    c, oid = client
    service.handle_payment_confirmed(oid)
    for path, body in [("processing", None), ("ship", {"tracking_number": "T1"}), ("deliver", None)]:
        url = f"/api/v1/orders/{oid}/{path}"
        assert c.post(url, json=body).status_code == 401
        assert c.post(url, json=body, headers=token("u1")).status_code == 403
        assert c.post(url, json=body, headers=ADMIN).status_code == 200


def test_cancel_by_owner_while_cancellable(client, service):
    c, oid = client
    url = f"/api/v1/orders/{oid}/cancel"
    assert c.post(url).status_code == 401
    assert c.post(url, headers=token("u2")).status_code == 403
    assert c.post(url, headers=token("u1")).status_code == 200
    assert c.post(url, headers=token("u1")).status_code == 409
