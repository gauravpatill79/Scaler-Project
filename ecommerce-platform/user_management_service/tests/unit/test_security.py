"""Audit item 16: default secrets are refused outside development; and
token verification rules shared by every service's security module."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import jwt
import pytest
from fastapi import HTTPException

from app.api import security

SECRET = "unit-test-secret-at-least-32-bytes-long"


def _token(secret=SECRET, **claims):
    body = {"sub": "u1", "exp": datetime.now(timezone.utc) + timedelta(minutes=5), **claims}
    return jwt.encode(body, secret, algorithm="HS256")


@pytest.fixture(autouse=True)
def _secret(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", SECRET)


@pytest.mark.parametrize("value", ["", security.DEV_JWT_SECRET, "too-short"])
def test_weak_or_default_secret_fails_fast_outside_development(monkeypatch, value):
    monkeypatch.setenv("ENVIRONMENT", "staging")
    monkeypatch.setenv("JWT_SECRET", value)
    with pytest.raises(RuntimeError):
        security.check_secrets()


def test_development_allows_the_default(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.setenv("JWT_SECRET", security.DEV_JWT_SECRET)
    security.check_secrets()


def test_valid_token_yields_principal():
    principal = security.decode_user_token(_token(iss="ecommerce-user-management", role="ADMIN"))
    assert (principal.subject, principal.is_admin) == ("u1", True)


def test_token_without_role_or_issuer_is_a_customer():
    assert security.decode_user_token(_token()).role == "CUSTOMER"


@pytest.mark.parametrize("token", [
    _token(secret="another-secret-that-is-long-enough-32b"),
    _token(iss="somebody-else"),
    _token(role="SUPERUSER"),
    jwt.encode({"sub": "u1"}, SECRET, algorithm="HS256"),
    jwt.encode({"sub": "u1", "exp": datetime.now(timezone.utc) - timedelta(seconds=1)}, SECRET, algorithm="HS256"),
])
def test_invalid_tokens_are_401(token):
    with pytest.raises(HTTPException) as exc:
        security.decode_user_token(token)
    assert exc.value.status_code == 401


def test_inactive_account_token_is_403():
    with pytest.raises(HTTPException) as exc:
        security.decode_user_token(_token(status="SUSPENDED"))
    assert exc.value.status_code == 403
