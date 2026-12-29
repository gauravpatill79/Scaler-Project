"""
Repository pattern + Interface Segregation: each interface exposes only the
methods its consumers actually need, and services depend on these
abstractions (DIP) rather than on MySQLConnector directly. Any storage engine
can be swapped in by implementing these ABCs.
"""
from __future__ import annotations

from abc import ABC, abstractmethod

from app.domain.models import PasswordResetToken, SocialAccount, User, UserProfile, UserSession


class UserRepository(ABC):
    @abstractmethod
    def add(self, user: User) -> None:
        """Inserts a new user; raises UserAlreadyExistsError if the email is
        taken. Never modifies an existing row."""

    @abstractmethod
    def save(self, user: User) -> None:
        """Updates an existing user by id."""

    @abstractmethod
    def find_by_id(self, user_id: str) -> User | None: ...

    @abstractmethod
    def find_by_email(self, email: str) -> User | None: ...

    @abstractmethod
    def record_failed_login(self, user_id: str, max_attempts: int, lock_minutes: int) -> None:
        """Atomically counts a failed sign-in; the attempt that reaches
        `max_attempts` sets locked_until and resets the counter. Concurrent
        guesses are all counted, which a read-modify-write would not do."""

    @abstractmethod
    def record_successful_login(self, user_id: str) -> None: ...

    @abstractmethod
    def unlock(self, user_id: str) -> None:
        """Clears a lockout and lifts a suspension."""

    @abstractmethod
    def exists_by_email(self, email: str) -> bool: ...


class UserProfileRepository(ABC):
    @abstractmethod
    def save(self, profile: UserProfile) -> None: ...

    @abstractmethod
    def find_by_user_id(self, user_id: str) -> UserProfile | None: ...


class SocialAccountRepository(ABC):
    @abstractmethod
    def save(self, account: SocialAccount) -> None: ...

    @abstractmethod
    def find_by_provider_id(self, provider: str, provider_user_id: str) -> SocialAccount | None: ...


class PasswordResetRepository(ABC):
    @abstractmethod
    def save(self, token: PasswordResetToken) -> None: ...

    @abstractmethod
    def find_valid_by_hash(self, token_hash: str) -> PasswordResetToken | None: ...

    @abstractmethod
    def mark_used(self, token_id: str) -> bool:
        """Marks the token used only if it is still unused; returns whether
        this caller claimed it, so a token can be redeemed once."""


class SessionRepository(ABC):
    @abstractmethod
    def add(self, session: UserSession) -> None: ...

    @abstractmethod
    def find_by_token_hash(self, token_hash: str) -> UserSession | None: ...

    @abstractmethod
    def revoke_if_active(self, session_id: str) -> bool:
        """Revokes the session only if it is not already revoked; returns
        whether this caller performed the revocation."""

    @abstractmethod
    def revoke_all_for_user(self, user_id: str) -> int: ...
