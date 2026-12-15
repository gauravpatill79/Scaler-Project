"""Registration must never modify an existing account. The previous upsert
updated the existing row's password hash when a concurrent registration
lost the race on the unique email."""
from __future__ import annotations

import pytest

from app.domain.exceptions import UserAlreadyExistsError


def test_duplicate_registration_is_rejected_and_keeps_the_original_password(ctx):
    original = ctx.user_service.register("ana@example.com", "first-password")

    with pytest.raises(UserAlreadyExistsError):
        ctx.user_service.register("ANA@example.com", "second-password")

    stored = ctx.users.find_by_id(original.id)
    assert ctx.hasher.verify("first-password", stored.password_hash)


def test_registration_lost_race_maps_to_conflict(ctx):
    ctx.user_service.register("ana@example.com", "first-password")
    ctx.users.exists_by_email = lambda email: False

    with pytest.raises(UserAlreadyExistsError):
        ctx.user_service.register("ana@example.com", "second-password")
