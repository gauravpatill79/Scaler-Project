"""Notification history is owner-only; retrying failed sends is admin-only."""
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



@pytest.fixture
def client(service, monkeypatch):
    monkeypatch.setenv("JWT_SECRET", SECRET)
    app.dependency_overrides[dependencies.get_notification_service] = lambda: service
    service.handle_event("user.registered", {"event_type": "user.registered", "user_id": "u1",
                                             "payload": {"email": "u1@example.com"},
                                             "occurred_at": "2026-12-15T00:00:00+00:00"})
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_history_is_owner_only(client):
    url = "/api/v1/users/u1/notifications"
    assert client.get(url).status_code == 401
    assert client.get(url, headers=token("u2")).status_code == 403
    response = client.get(url, headers=token("u1"))
    assert response.status_code == 200 and len(response.json()) == 1


def test_retry_is_admin_only(client):
    url = "/api/v1/notifications/retry-failed"
    assert client.post(url).status_code == 401
    assert client.post(url, headers=token("u1")).status_code == 403
    assert client.post(url, headers=ADMIN).status_code == 200
