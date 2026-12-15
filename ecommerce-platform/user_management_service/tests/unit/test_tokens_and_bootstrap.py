from __future__ import annotations

import pytest

from app.domain.enums import UserRole
from app.services import admin_bootstrap
from app.services.admin_bootstrap import ensure_admin


def test_access_token_carries_issuer_and_role(ctx):
    user, pair = ctx.register_and_login()
    claims = ctx.tokens.decode(pair.access_token)
    assert claims["iss"] == "ecommerce-user-management"
    assert claims["role"] == "CUSTOMER"
    assert claims["sub"] == user.id


def test_bootstrap_creates_an_admin_once(ctx):
    first = ensure_admin(ctx.users, ctx.hasher, "Admin@Example.com", "admin-password")
    second = ensure_admin(ctx.users, ctx.hasher, "admin@example.com", "other-password")

    assert first.id == second.id
    assert ctx.users.find_by_email("admin@example.com").role == UserRole.ADMIN
    assert ctx.hasher.verify("admin-password", ctx.users.find_by_id(first.id).password_hash)


def test_bootstrap_never_promotes_an_existing_customer(ctx):
    customer = ctx.user_service.register("someone@example.com", "password-1")
    ensure_admin(ctx.users, ctx.hasher, "someone@example.com", "admin-password")
    assert ctx.users.find_by_id(customer.id).role == UserRole.CUSTOMER


def test_default_admin_password_is_refused_outside_development(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("ADMIN_BOOTSTRAP_PASSWORD", admin_bootstrap.DEV_ADMIN_PASSWORD)
    with pytest.raises(RuntimeError):
        admin_bootstrap.check_admin_bootstrap()
