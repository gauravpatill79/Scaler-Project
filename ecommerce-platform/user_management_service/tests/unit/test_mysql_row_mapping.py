"""Regression tests for audit H1 and item 3: rows as mysql-connector returns
them (naive DATETIMEs, every schema column present) must map to entities."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from app.repository.mysql_repository import _row_to_profile, _row_to_reset_token, _row_to_session, _row_to_user


def _naive_utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def test_profile_row_with_updated_at_column_maps():
    row = {"user_id": "u1", "first_name": "Ana", "last_name": "Lee", "avatar_url": None,
           "date_of_birth": date(1990, 1, 2), "address_line1": None, "address_line2": None, "city": "Pune",
           "state": None, "postal_code": None, "country": "IN", "updated_at": _naive_utc_now()}
    profile = _row_to_profile(row)
    assert profile.first_name == "Ana" and profile.city == "Pune"


def test_reset_token_from_naive_row_is_valid_and_aware():
    row = {"id": "t1", "user_id": "u1", "token_hash": "h", "used": 0,
           "expires_at": _naive_utc_now() + timedelta(minutes=30), "created_at": _naive_utc_now()}
    token = _row_to_reset_token(row)
    assert token.expires_at.tzinfo is not None
    assert token.is_valid()
    assert token.used is False


def test_expired_naive_reset_token_is_invalid():
    row = {"id": "t1", "user_id": "u1", "token_hash": "h", "used": 0,
           "expires_at": _naive_utc_now() - timedelta(seconds=1), "created_at": _naive_utc_now()}
    assert not _row_to_reset_token(row).is_valid()


def test_user_row_datetimes_are_aware():
    now = _naive_utc_now()
    user = _row_to_user({"id": "u1", "email": "a@b.c", "phone": None, "password_hash": "x", "status": "ACTIVE",
                         "role": "CUSTOMER", "failed_login_attempts": 0, "locked_until": None,
                         "last_login_at": now, "created_at": now, "updated_at": now})
    assert user.created_at.tzinfo is not None and user.last_login_at.tzinfo is not None


def test_session_row_is_aware_and_not_expired():
    now = _naive_utc_now()
    session = _row_to_session({"id": "s1", "user_id": "u1", "refresh_token_hash": "h", "user_agent": None,
                               "ip_address": None, "expires_at": now + timedelta(days=1), "revoked": 0,
                               "created_at": now})
    assert not session.is_expired()
    assert session.revoked is False
