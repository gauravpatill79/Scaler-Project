from __future__ import annotations

import os
from abc import ABC, abstractmethod
from datetime import datetime, timedelta, timezone

import jwt

from app.domain.exceptions import InvalidOrExpiredTokenError
from app.domain.models import User


class TokenService(ABC):
    @abstractmethod
    def issue_access_token(self, user: User) -> str: ...

    @abstractmethod
    def decode(self, token: str) -> dict: ...

    @property
    @abstractmethod
    def access_ttl_seconds(self) -> int: ...


class JWTTokenService(TokenService):
    """Stateless auth tokens. Session revocation, if needed, is handled by
    checking the `user_sessions` table for refresh tokens — access tokens
    stay short-lived (see ACCESS_TOKEN_TTL_MIN) so revocation lag is bounded.
    """

    def __init__(self, secret: str | None = None, algorithm: str = "HS256", ttl_minutes: int = 30):
        self._secret = secret or os.getenv("JWT_SECRET", "change-me-in-production")
        # The API gateway's JWT plugin selects the signing credential by the
        # `iss` claim, so every access token names this issuer.
        self._issuer = os.getenv("JWT_ISSUER", "ecommerce-user-management")
        self._algorithm = algorithm
        self._ttl_minutes = ttl_minutes

    @property
    def access_ttl_seconds(self) -> int:
        return self._ttl_minutes * 60

    def issue_access_token(self, user: User) -> str:
        now = datetime.now(timezone.utc)
        payload = {
            "iss": self._issuer,
            "sub": user.id,
            "email": user.email,
            "status": user.status.value,
            "role": user.role.value,
            "iat": now,
            "exp": now + timedelta(minutes=self._ttl_minutes),
        }
        return jwt.encode(payload, self._secret, algorithm=self._algorithm)

    def decode(self, token: str) -> dict:
        try:
            return jwt.decode(token, self._secret, algorithms=[self._algorithm])
        except jwt.PyJWTError as exc:
            raise InvalidOrExpiredTokenError("access token") from exc
