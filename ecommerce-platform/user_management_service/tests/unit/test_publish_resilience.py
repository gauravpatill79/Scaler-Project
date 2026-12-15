"""Regression tests for audit item 4: a Kafka outage after the database
write must not fail the request."""
from __future__ import annotations

from app.domain.enums import AuthProviderType
from tests.fakes import FailingPublisher


def test_register_login_profile_and_reset_succeed_when_kafka_is_down(make_ctx):
    ctx = make_ctx(publisher=FailingPublisher())

    user = ctx.user_service.register("ana@example.com", "correct-horse")
    pair = ctx.auth.login(AuthProviderType.EMAIL_PASSWORD, {"email": "ana@example.com", "password": "correct-horse"})
    profile = ctx.user_service.update_profile(user.id, city="Pune")
    raw = ctx.reset.request_reset("ana@example.com")
    ctx.reset.confirm_reset(raw, "new-password-1")

    assert pair.access_token and pair.refresh_token
    assert profile.city == "Pune"
    assert ctx.hasher.verify("new-password-1", ctx.users.find_by_id(user.id).password_hash)
