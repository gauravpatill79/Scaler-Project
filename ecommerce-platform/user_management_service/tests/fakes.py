from __future__ import annotations

import copy
import threading
from datetime import datetime, timedelta, timezone

from app.domain.enums import UserStatus
from app.domain.exceptions import SocialAccountAlreadyLinkedError, UserAlreadyExistsError
from app.domain.models import PasswordResetToken, SocialAccount, User, UserProfile, UserSession
from app.infrastructure.messaging.event_publisher import EventPublisher, UserEvent
from app.infrastructure.security.password_hasher import PasswordHasher
from app.repository.interfaces import (
    PasswordResetRepository,
    SessionRepository,
    SocialAccountRepository,
    UserProfileRepository,
    UserRepository,
)


class InMemoryUserRepository(UserRepository):
    def __init__(self):
        self._lock = threading.Lock()
        self._users: dict[str, User] = {}

    def add(self, user: User) -> None:
        with self._lock:
            if any(u.email == user.email for u in self._users.values()):
                raise UserAlreadyExistsError(user.email)
            self._users[user.id] = copy.deepcopy(user)

    def save(self, user: User) -> None:
        with self._lock:
            self._users[user.id] = copy.deepcopy(user)

    def find_by_id(self, user_id: str) -> User | None:
        with self._lock:
            u = self._users.get(user_id)
            return copy.deepcopy(u) if u else None

    def find_by_email(self, email: str) -> User | None:
        with self._lock:
            u = next((u for u in self._users.values() if u.email == email.strip().lower()), None)
            return copy.deepcopy(u) if u else None

    def exists_by_email(self, email: str) -> bool:
        return self.find_by_email(email) is not None

    def record_failed_login(self, user_id: str, max_attempts: int, lock_minutes: int) -> None:
        with self._lock:
            user = self._users[user_id]
            if user.failed_login_attempts + 1 >= max_attempts:
                user.locked_until = datetime.now(timezone.utc) + timedelta(minutes=lock_minutes)
                user.failed_login_attempts = 0
            else:
                user.failed_login_attempts += 1

    def record_successful_login(self, user_id: str) -> None:
        with self._lock:
            user = self._users[user_id]
            user.failed_login_attempts = 0
            user.locked_until = None
            user.last_login_at = datetime.now(timezone.utc)

    def unlock(self, user_id: str) -> None:
        with self._lock:
            user = self._users[user_id]
            user.failed_login_attempts = 0
            user.locked_until = None
            if user.status == UserStatus.SUSPENDED:
                user.status = UserStatus.ACTIVE


class InMemoryProfileRepository(UserProfileRepository):
    def __init__(self):
        self.profiles: dict[str, UserProfile] = {}

    def save(self, profile: UserProfile) -> None:
        self.profiles[profile.user_id] = copy.deepcopy(profile)

    def find_by_user_id(self, user_id: str) -> UserProfile | None:
        p = self.profiles.get(user_id)
        return copy.deepcopy(p) if p else None


class InMemorySocialRepository(SocialAccountRepository):
    def __init__(self):
        self.accounts: list[SocialAccount] = []

    def save(self, account: SocialAccount) -> None:
        if self.find_by_provider_id(account.provider.value, account.provider_user_id) is not None:
            raise SocialAccountAlreadyLinkedError(account.provider.value)
        self.accounts.append(account)

    def find_by_provider_id(self, provider: str, provider_user_id: str) -> SocialAccount | None:
        return next((a for a in self.accounts
                     if a.provider.value == provider and a.provider_user_id == provider_user_id), None)


class InMemoryResetRepository(PasswordResetRepository):
    def __init__(self):
        self._lock = threading.Lock()
        self.tokens: dict[str, PasswordResetToken] = {}

    def save(self, token: PasswordResetToken) -> None:
        self.tokens[token.id] = copy.deepcopy(token)

    def find_valid_by_hash(self, token_hash: str) -> PasswordResetToken | None:
        t = next((t for t in self.tokens.values() if t.token_hash == token_hash and t.is_valid()), None)
        return copy.deepcopy(t) if t else None

    def mark_used(self, token_id: str) -> bool:
        with self._lock:
            token = self.tokens[token_id]
            if token.used:
                return False
            token.used = True
            return True


class InMemorySessionRepository(SessionRepository):
    def __init__(self):
        self._lock = threading.Lock()
        self.sessions: dict[str, UserSession] = {}

    def add(self, session: UserSession) -> None:
        with self._lock:
            self.sessions[session.id] = copy.deepcopy(session)

    def find_by_token_hash(self, token_hash: str) -> UserSession | None:
        with self._lock:
            s = next((s for s in self.sessions.values() if s.refresh_token_hash == token_hash), None)
            return copy.deepcopy(s) if s else None

    def revoke_if_active(self, session_id: str) -> bool:
        with self._lock:
            session = self.sessions.get(session_id)
            if session is None or session.revoked:
                return False
            session.revoked = True
            return True

    def revoke_all_for_user(self, user_id: str) -> int:
        with self._lock:
            active = [s for s in self.sessions.values() if s.user_id == user_id and not s.revoked]
            for s in active:
                s.revoked = True
            return len(active)

    def active_count(self, user_id: str) -> int:
        return sum(1 for s in self.sessions.values() if s.user_id == user_id and not s.revoked)


class FastHasher(PasswordHasher):
    """Reversible stand-in so tests do not pay bcrypt's cost."""

    def hash(self, raw_password: str) -> str:
        return "h:" + raw_password

    def verify(self, raw_password: str, hashed: str) -> bool:
        return hashed == "h:" + raw_password


class FailingPublisher(EventPublisher):
    def publish(self, topic: str, event: UserEvent) -> None:
        raise ConnectionError("broker unavailable")
