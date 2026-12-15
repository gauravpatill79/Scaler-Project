"""Audit item 8: repeated failed sign-ins lock the account for a while
instead of suspending it permanently, and an admin can unlock it."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.domain.enums import AuthProviderType, UserStatus
from app.domain.exceptions import AccountLockedError, InvalidCredentialsError
from app.services.auth_providers import EmailPasswordAuthProvider


def _login(ctx, password):
    return ctx.auth.login(AuthProviderType.EMAIL_PASSWORD, {"email": "ana@example.com", "password": password})


def test_five_failures_lock_temporarily_and_do_not_suspend(ctx):
    user = ctx.user_service.register("ana@example.com", "correct-horse")
    for _ in range(5):
        with pytest.raises(InvalidCredentialsError):
            _login(ctx, "wrong")

    stored = ctx.users.find_by_id(user.id)
    assert stored.status == UserStatus.ACTIVE
    assert stored.locked_until > datetime.now(timezone.utc)
    with pytest.raises(AccountLockedError):
        _login(ctx, "correct-horse")


def test_lock_expires(ctx):
    user = ctx.user_service.register("ana@example.com", "correct-horse")
    for _ in range(5):
        with pytest.raises(InvalidCredentialsError):
            _login(ctx, "wrong")
    ctx.users._users[user.id].locked_until = datetime.now(timezone.utc) - timedelta(seconds=1)

    assert _login(ctx, "correct-horse").access_token


def test_success_resets_the_counter(ctx):
    ctx.user_service.register("ana@example.com", "correct-horse")
    for _ in range(4):
        with pytest.raises(InvalidCredentialsError):
            _login(ctx, "wrong")
    _login(ctx, "correct-horse")
    for _ in range(4):
        with pytest.raises(InvalidCredentialsError):
            _login(ctx, "wrong")
    assert _login(ctx, "correct-horse").access_token


def test_admin_unlock_clears_lock_and_suspension(ctx):
    user = ctx.user_service.register("ana@example.com", "correct-horse")
    for _ in range(5):
        with pytest.raises(InvalidCredentialsError):
            _login(ctx, "wrong")
    ctx.users._users[user.id].status = UserStatus.SUSPENDED

    ctx.user_service.unlock(user.id)

    assert _login(ctx, "correct-horse").access_token


def test_thresholds_are_configurable(ctx):
    ctx.user_service.register("ana@example.com", "correct-horse")
    provider = EmailPasswordAuthProvider(ctx.users, ctx.hasher, max_failed_attempts=2, lock_minutes=1)
    for _ in range(2):
        with pytest.raises(InvalidCredentialsError):
            provider.authenticate({"email": "ana@example.com", "password": "wrong"})
    with pytest.raises(AccountLockedError):
        provider.authenticate({"email": "ana@example.com", "password": "correct-horse"})
