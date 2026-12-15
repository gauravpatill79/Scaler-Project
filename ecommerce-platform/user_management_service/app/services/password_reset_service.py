from __future__ import annotations

import hashlib
import secrets

from app.domain.enums import UserEventType
from app.domain.exceptions import InvalidOrExpiredTokenError, WeakPasswordError
from app.infrastructure.messaging.event_publisher import EventPublisher, UserEvent, publish_safely
from app.infrastructure.security.password_hasher import PasswordHasher
from app.repository.interfaces import PasswordResetRepository, SessionRepository, UserRepository
from app.services.user_service import MIN_PASSWORD_LENGTH


def _hash_token(raw_token: str) -> str:
    # Reset tokens are single-use and short-lived, so a fast SHA-256 digest
    # (rather than bcrypt) is sufficient and keeps lookups cheap.
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


class PasswordResetService:
    def __init__(
        self,
        user_repo: UserRepository,
        reset_repo: PasswordResetRepository,
        hasher: PasswordHasher,
        publisher: EventPublisher,
        session_repo: SessionRepository,
    ):
        self._user_repo = user_repo
        self._reset_repo = reset_repo
        self._hasher = hasher
        self._publisher = publisher
        self._sessions = session_repo

    def request_reset(self, email: str) -> str | None:
        """Returns the raw token to embed in the emailed reset link.
        Returns None silently if the email is unknown — never reveal
        whether an email is registered (prevents user enumeration).
        """
        user = self._user_repo.find_by_email(email)
        if user is None:
            return None

        raw_token = secrets.token_urlsafe(32)
        reset_token = user.new_reset_token(user.id, _hash_token(raw_token))
        self._reset_repo.save(reset_token)

        publish_safely(
            self._publisher,
            UserEventType.PASSWORD_RESET_REQUESTED.value,
            UserEvent(
                event_type=UserEventType.PASSWORD_RESET_REQUESTED,
                user_id=user.id,
                payload={"email": user.email, "reset_token": raw_token},
            ),
        )
        return raw_token

    def confirm_reset(self, raw_token: str, new_password: str) -> None:
        if len(new_password) < MIN_PASSWORD_LENGTH:
            raise WeakPasswordError(f"must be at least {MIN_PASSWORD_LENGTH} characters")

        token = self._reset_repo.find_valid_by_hash(_hash_token(raw_token))
        if token is None or not token.is_valid():
            raise InvalidOrExpiredTokenError("password reset token")

        user = self._user_repo.find_by_id(token.user_id)
        if user is None:
            raise InvalidOrExpiredTokenError("password reset token")

        # Claim the token before changing anything: of two concurrent
        # confirms with the same link, only the one that flips `used` may
        # set the password.
        if not self._reset_repo.mark_used(token.id):
            raise InvalidOrExpiredTokenError("password reset token")

        user.set_password_hash(self._hasher.hash(new_password))
        self._user_repo.save(user)
        # Whoever triggered the reset may have done so because the account
        # was compromised, so existing refresh tokens must stop working.
        self._sessions.revoke_all_for_user(user.id)

        publish_safely(
            self._publisher,
            UserEventType.PASSWORD_RESET_COMPLETED.value,
            UserEvent(event_type=UserEventType.PASSWORD_RESET_COMPLETED, user_id=user.id, payload={}),
        )
