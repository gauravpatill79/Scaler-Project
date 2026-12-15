"""Session management (PRD 6.2). Login issues a short-lived JWT access token
and an opaque refresh token. Refresh rotates: the presented session is
revoked with a conditional update, so of several concurrent refreshes with
one token exactly one obtains a new pair. Presenting a token that was
already rotated means it was copied, so every session of that user is
revoked."""
from __future__ import annotations

import hashlib
import logging
import os
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from app.domain.exceptions import InvalidRefreshTokenError
from app.domain.models import User, UserSession
from app.infrastructure.security.token_service import TokenService
from app.repository.interfaces import SessionRepository, UserRepository

logger = logging.getLogger(__name__)


def hash_refresh_token(raw_token: str) -> str:
    # The token carries 384 bits of randomness, so an unsalted fast digest
    # is not brute-forceable and keeps the lookup a single indexed query.
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class TokenPair:
    access_token: str
    refresh_token: str
    expires_in: int


class SessionService:
    def __init__(
        self,
        user_repo: UserRepository,
        session_repo: SessionRepository,
        token_service: TokenService,
        ttl_days: int | None = None,
    ):
        self._users = user_repo
        self._sessions = session_repo
        self._tokens = token_service
        self._ttl = timedelta(days=ttl_days if ttl_days is not None else int(os.getenv("REFRESH_TOKEN_TTL_DAYS", "7")))

    def start(self, user: User, user_agent: str | None = None, ip_address: str | None = None) -> TokenPair:
        raw = secrets.token_urlsafe(48)
        self._sessions.add(
            UserSession(
                user_id=user.id,
                refresh_token_hash=hash_refresh_token(raw),
                expires_at=datetime.now(timezone.utc) + self._ttl,
                user_agent=(user_agent or "")[:255] or None,
                ip_address=ip_address,
            )
        )
        return TokenPair(self._tokens.issue_access_token(user), raw, self._tokens.access_ttl_seconds)

    def refresh(self, raw_token: str, user_agent: str | None = None, ip_address: str | None = None) -> TokenPair:
        session = self._sessions.find_by_token_hash(hash_refresh_token(raw_token))
        if session is None:
            raise InvalidRefreshTokenError()
        if session.revoked:
            revoked = self._sessions.revoke_all_for_user(session.user_id)
            logger.warning("Rotated refresh token reused for user %s; revoked %d sessions", session.user_id, revoked)
            raise InvalidRefreshTokenError()
        if session.is_expired():
            raise InvalidRefreshTokenError()

        user = self._users.find_by_id(session.user_id)
        if user is None:
            raise InvalidRefreshTokenError()
        user.ensure_active()

        if not self._sessions.revoke_if_active(session.id):
            raise InvalidRefreshTokenError()
        return self.start(user, user_agent, ip_address)

    def logout(self, raw_token: str) -> None:
        session = self._sessions.find_by_token_hash(hash_refresh_token(raw_token))
        if session is not None:
            self._sessions.revoke_if_active(session.id)

    def revoke_all(self, user_id: str) -> int:
        return self._sessions.revoke_all_for_user(user_id)
