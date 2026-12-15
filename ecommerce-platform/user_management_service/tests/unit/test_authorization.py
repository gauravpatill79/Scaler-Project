"""Every non-public route is refused without a token, with another user's
token, and with a customer token where the admin role is required."""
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


@pytest.fixture
def client(ctx, monkeypatch):
    monkeypatch.setenv("JWT_SECRET", SECRET)
    app.dependency_overrides.update({
        dependencies.get_user_service: lambda: ctx.user_service,
        dependencies.get_auth_service: lambda: ctx.auth,
        dependencies.get_session_service: lambda: ctx.session_service,
        dependencies.get_password_reset_service: lambda: ctx.reset,
    })
    owner = ctx.user_service.register("owner@example.com", "password-1")
    yield TestClient(app), owner.id
    app.dependency_overrides.clear()


OWNER_ROUTES = [
    ("GET", "/api/v1/users/{uid}/profile", None),
    ("PATCH", "/api/v1/users/{uid}/profile", {"city": "Pune"}),
]
ADMIN_ROUTES = [("POST", "/api/v1/users/{uid}/unlock", None)]


@pytest.mark.parametrize("method,path,body", OWNER_ROUTES + ADMIN_ROUTES)
def test_no_token_is_401(client, method, path, body):
    c, uid = client
    assert c.request(method, path.format(uid=uid), json=body).status_code == 401


@pytest.mark.parametrize("method,path,body", OWNER_ROUTES)
def test_other_users_token_is_403(client, method, path, body):
    c, uid = client
    assert c.request(method, path.format(uid=uid), json=body, headers=token("someone-else")).status_code == 403


@pytest.mark.parametrize("method,path,body", OWNER_ROUTES)
def test_owner_is_allowed(client, method, path, body):
    c, uid = client
    assert c.request(method, path.format(uid=uid), json=body, headers=token(uid)).status_code == 200


@pytest.mark.parametrize("method,path,body", ADMIN_ROUTES)
def test_customer_token_on_admin_route_is_403(client, method, path, body):
    c, uid = client
    assert c.request(method, path.format(uid=uid), json=body, headers=token(uid)).status_code == 403


@pytest.mark.parametrize("method,path,body", ADMIN_ROUTES)
def test_admin_is_allowed(client, method, path, body):
    c, uid = client
    assert c.request(method, path.format(uid=uid), json=body, headers=token("admin-1", "ADMIN")).status_code == 204


def test_public_routes_need_no_token(client):
    c, _ = client
    registered = c.post("/api/v1/users/register", json={"email": "new@example.com", "password": "password-1"})
    assert registered.status_code == 201
    login = c.post("/api/v1/users/login", json={"email": "new@example.com", "password": "password-1"})
    assert login.status_code == 200
    refresh = c.post("/api/v1/users/refresh", json={"refresh_token": login.json()["refresh_token"]})
    assert refresh.status_code == 200
    assert c.post("/api/v1/users/logout", json={"refresh_token": "anything"}).status_code == 204
    assert c.post("/api/v1/users/password-reset/request", json={"email": "new@example.com"}).status_code == 202
    confirm = c.post("/api/v1/users/password-reset/confirm", json={"token": "x", "new_password": "password-2"})
    assert confirm.status_code == 400
