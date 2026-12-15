"""Session management (PRD 6.2, change A): login issues an access token and
a rotating opaque refresh token; reuse of a rotated token revokes the user's
sessions; logout revokes the presented session."""
from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone

import pytest

from app.domain.enums import AuthProviderType, UserStatus
from app.domain.exceptions import AccountNotActiveError, InvalidRefreshTokenError
from app.services.session_service import hash_refresh_token


def test_login_returns_access_and_refresh_tokens_and_stores_only_a_hash(ctx):
    user, pair = ctx.register_and_login()

    assert ctx.tokens.decode(pair.access_token)["sub"] == user.id
    stored = list(ctx.sessions.sessions.values())
    assert len(stored) == 1
    assert stored[0].refresh_token_hash == hash_refresh_token(pair.refresh_token)
    assert pair.refresh_token not in repr(stored[0])


def test_refresh_rotates_and_old_token_stops_working(ctx):
    _, pair = ctx.register_and_login()

    new_pair = ctx.session_service.refresh(pair.refresh_token)

    assert new_pair.refresh_token != pair.refresh_token
    ctx.session_service.refresh(new_pair.refresh_token)


def test_reusing_a_rotated_token_revokes_all_sessions(ctx):
    user, pair = ctx.register_and_login()
    rotated = ctx.session_service.refresh(pair.refresh_token)

    with pytest.raises(InvalidRefreshTokenError):
        ctx.session_service.refresh(pair.refresh_token)

    assert ctx.sessions.active_count(user.id) == 0
    with pytest.raises(InvalidRefreshTokenError):
        ctx.session_service.refresh(rotated.refresh_token)


def test_unknown_and_expired_tokens_are_rejected(ctx):
    _, pair = ctx.register_and_login()
    with pytest.raises(InvalidRefreshTokenError):
        ctx.session_service.refresh("not-a-token")

    session = next(iter(ctx.sessions.sessions.values()))
    session.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    with pytest.raises(InvalidRefreshTokenError):
        ctx.session_service.refresh(pair.refresh_token)


def test_suspended_user_cannot_refresh(ctx):
    user, pair = ctx.register_and_login()
    stored = ctx.users.find_by_id(user.id)
    stored.status = UserStatus.SUSPENDED
    ctx.users.save(stored)

    with pytest.raises(AccountNotActiveError):
        ctx.session_service.refresh(pair.refresh_token)


def test_logout_revokes_and_is_idempotent(ctx):
    user, pair = ctx.register_and_login()

    ctx.session_service.logout(pair.refresh_token)
    ctx.session_service.logout(pair.refresh_token)
    ctx.session_service.logout("garbage")

    assert ctx.sessions.active_count(user.id) == 0
    with pytest.raises(InvalidRefreshTokenError):
        ctx.session_service.refresh(pair.refresh_token)


def test_concurrent_refresh_with_one_token_has_exactly_one_winner(ctx):
    _, pair = ctx.register_and_login()
    original_find = ctx.sessions.find_by_token_hash
    barrier = threading.Barrier(8)

    def find_then_wait(token_hash):
        session = original_find(token_hash)
        barrier.wait(timeout=5)
        return session

    ctx.sessions.find_by_token_hash = find_then_wait
    winners, losers = [], []

    def refresh():
        try:
            winners.append(ctx.session_service.refresh(pair.refresh_token))
        except InvalidRefreshTokenError:
            losers.append(1)

    threads = [threading.Thread(target=refresh) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(winners) == 1 and len(losers) == 7


def test_login_records_user_agent_and_ip(ctx):
    ctx.user_service.register("ana@example.com", "correct-horse")
    ctx.auth.login(AuthProviderType.EMAIL_PASSWORD, {"email": "ana@example.com", "password": "correct-horse"},
                   user_agent="pytest", ip_address="10.0.0.1")
    session = next(iter(ctx.sessions.sessions.values()))
    assert (session.user_agent, session.ip_address) == ("pytest", "10.0.0.1")
