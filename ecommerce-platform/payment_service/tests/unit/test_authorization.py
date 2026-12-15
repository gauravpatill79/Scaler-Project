"""Payments and receipts are visible to their owner and admins; manual
charges and refunds are admin-only."""
from __future__ import annotations

from decimal import Decimal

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



@pytest.fixture
def client(service, monkeypatch):
    monkeypatch.setenv("JWT_SECRET", SECRET)
    app.dependency_overrides[dependencies.get_payment_service] = lambda: service
    payment = service.process_payment("o1", "u1", Decimal("10.00"), "INR", "CARD")
    yield TestClient(app), payment.id
    app.dependency_overrides.clear()


@pytest.mark.parametrize("path", ["/api/v1/payments/{pid}", "/api/v1/payments/by-order/o1",
                                  "/api/v1/payments/{pid}/receipt"])
def test_reads_are_owner_or_admin(client, path):
    c, pid = client
    url = path.format(pid=pid)
    assert c.get(url).status_code == 401
    assert c.get(url, headers=token("u2")).status_code == 403
    assert c.get(url, headers=token("u1")).status_code == 200
    assert c.get(url, headers=ADMIN).status_code == 200


def test_manual_charge_is_admin_only(client):
    c, _ = client
    body = {"order_id": "o2", "user_id": "u1", "amount": "5.00", "method": "UPI"}
    assert c.post("/api/v1/payments", json=body).status_code == 401
    assert c.post("/api/v1/payments", json=body, headers=token("u1")).status_code == 403
    assert c.post("/api/v1/payments", json=body, headers=ADMIN).status_code == 201


def test_refund_is_admin_only(client):
    c, _ = client
    url = "/api/v1/payments/by-order/o1/refund"
    assert c.post(url).status_code == 401
    assert c.post(url, headers=token("u1")).status_code == 403
    assert c.post(url, headers=ADMIN).status_code == 200
