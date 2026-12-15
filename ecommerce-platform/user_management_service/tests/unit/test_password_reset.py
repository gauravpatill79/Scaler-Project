from __future__ import annotations

import threading

import pytest

from app.domain.enums import AuthProviderType

from app.domain.exceptions import InvalidOrExpiredTokenError


def test_reset_token_is_single_use(ctx):
    ctx.user_service.register("ana@example.com", "old-password")
    raw = ctx.reset.request_reset("ana@example.com")
    ctx.reset.confirm_reset(raw, "new-password-1")

    with pytest.raises(InvalidOrExpiredTokenError):
        ctx.reset.confirm_reset(raw, "new-password-2")


def test_concurrent_confirms_with_one_token_have_one_winner(ctx):
    """Audit M3: the token was read, then marked used unconditionally."""
    user = ctx.user_service.register("ana@example.com", "old-password")
    raw = ctx.reset.request_reset("ana@example.com")
    original_find = ctx.resets.find_valid_by_hash
    barrier = threading.Barrier(2)

    def find_then_wait(token_hash):
        token = original_find(token_hash)
        barrier.wait(timeout=5)
        return token

    ctx.resets.find_valid_by_hash = find_then_wait
    outcomes = []

    def confirm(password):
        try:
            ctx.reset.confirm_reset(raw, password)
            outcomes.append(password)
        except InvalidOrExpiredTokenError:
            outcomes.append("rejected")

    threads = [threading.Thread(target=confirm, args=(p,)) for p in ("winner-pass-1", "winner-pass-2")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    winners = [o for o in outcomes if o != "rejected"]
    assert len(winners) == 1
    assert ctx.hasher.verify(winners[0], ctx.users.find_by_id(user.id).password_hash)


def test_completing_a_reset_revokes_every_session(ctx):
    user, _ = ctx.register_and_login()
    ctx.auth.login(AuthProviderType.EMAIL_PASSWORD, {"email": "ana@example.com", "password": "correct-horse"})
    assert ctx.sessions.active_count(user.id) == 2

    raw = ctx.reset.request_reset("ana@example.com")
    ctx.reset.confirm_reset(raw, "new-password-1")

    assert ctx.sessions.active_count(user.id) == 0


def test_unknown_email_returns_none_and_publishes_nothing(ctx):
    assert ctx.reset.request_reset("nobody@example.com") is None
    assert ctx.publisher.published == []
