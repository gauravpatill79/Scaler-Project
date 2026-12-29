"""
Strategy pattern: AuthService holds a list of AuthProvider strategies and
picks the one matching the request. Adding Apple/Facebook login later means
adding a new class here — AuthService itself never changes (Open/Closed
Principle).
"""
from __future__ import annotations

import os
from abc import ABC, abstractmethod

from typing import Callable

from app.domain.enums import AuthProviderType, UserEventType
from app.domain.exceptions import (
    InvalidCredentialsError,
    SocialAccountAlreadyLinkedError,
    SocialEmailNotVerifiedError,
    UserAlreadyExistsError,
)
from app.domain.models import SocialAccount, User, UserProfile
from app.infrastructure.messaging.event_publisher import EventPublisher, UserEvent, publish_safely
from app.infrastructure.security.google_verifier import VerifiedIdentity
from app.infrastructure.security.password_hasher import PasswordHasher
from app.repository.interfaces import SocialAccountRepository, UserProfileRepository, UserRepository


class AuthProvider(ABC):
    provider_type: AuthProviderType

    @abstractmethod
    def supports(self, provider_type: AuthProviderType) -> bool: ...

    @abstractmethod
    def authenticate(self, credentials: dict) -> User: ...


class EmailPasswordAuthProvider(AuthProvider):
    provider_type = AuthProviderType.EMAIL_PASSWORD

    def __init__(
        self,
        user_repo: UserRepository,
        hasher: PasswordHasher,
        max_failed_attempts: int | None = None,
        lock_minutes: int | None = None,
    ):
        self._user_repo = user_repo
        self._hasher = hasher
        self._max_attempts = max_failed_attempts or int(os.getenv("LOGIN_MAX_FAILED_ATTEMPTS", "5"))
        self._lock_minutes = lock_minutes or int(os.getenv("LOGIN_LOCKOUT_MINUTES", "15"))

    def supports(self, provider_type: AuthProviderType) -> bool:
        return provider_type == self.provider_type

    def authenticate(self, credentials: dict) -> User:
        email = credentials["email"]
        raw_password = credentials["password"]

        user = self._user_repo.find_by_email(email)
        if user is None or user.password_hash is None:
            raise InvalidCredentialsError()
        # Checked before the password so a locked account gives no signal
        # about whether a guess was right.
        user.ensure_not_locked()

        if not self._hasher.verify(raw_password, user.password_hash):
            self._user_repo.record_failed_login(user.id, self._max_attempts, self._lock_minutes)
            raise InvalidCredentialsError()

        self._user_repo.record_successful_login(user.id)
        return user


class SocialAuthProvider(AuthProvider):
    """Sign-in and registration with a social identity (PRD 1.1). The token
    check differs per network and is injected; the account flow is shared:
    a known link signs in; otherwise the identity is linked to the account
    with the same email, or a new account is created. Linking requires the
    provider to have verified the email, so an unverified address on a
    social account cannot take over the matching local account."""

    def __init__(
        self,
        provider_type: AuthProviderType,
        user_repo: UserRepository,
        social_repo: SocialAccountRepository,
        token_verifier: Callable[[str], VerifiedIdentity],
        profile_repo: UserProfileRepository | None = None,
        publisher: EventPublisher | None = None,
    ):
        self.provider_type = provider_type
        self._user_repo = user_repo
        self._social_repo = social_repo
        self._verify_external_token = token_verifier
        self._profiles = profile_repo
        self._publisher = publisher

    def supports(self, provider_type: AuthProviderType) -> bool:
        return provider_type == self.provider_type

    def authenticate(self, credentials: dict) -> User:
        raw_token = credentials.get("id_token")
        if not raw_token:
            raise InvalidCredentialsError()
        identity = self._verify_external_token(raw_token)

        link = self._social_repo.find_by_provider_id(self.provider_type.value, identity.subject)
        if link is not None:
            return self._signed_in(link.user_id)

        if not identity.email_verified:
            raise SocialEmailNotVerifiedError()

        user = self._user_repo.find_by_email(identity.email)
        created = False
        if user is None:
            user = User(email=identity.email)
            user.activate()  # the provider verified the email
            try:
                self._user_repo.add(user)
                created = True
            except UserAlreadyExistsError:
                user = self._user_repo.find_by_email(identity.email)

        try:
            self._social_repo.save(
                SocialAccount(user_id=user.id, provider=self.provider_type, provider_user_id=identity.subject)
            )
        except SocialAccountAlreadyLinkedError:
            # A concurrent first sign-in with the same identity linked it.
            link = self._social_repo.find_by_provider_id(self.provider_type.value, identity.subject)
            if link is None or link.user_id != user.id:
                raise
        if created:
            self._on_registered(user, identity)
        return self._signed_in(user.id)

    def _signed_in(self, user_id: str) -> User:
        user = self._user_repo.find_by_id(user_id)
        if user is None:
            raise InvalidCredentialsError()
        self._user_repo.record_successful_login(user.id)
        return user

    def _on_registered(self, user: User, identity: VerifiedIdentity) -> None:
        if self._profiles is not None:
            self._profiles.save(
                UserProfile(user_id=user.id, first_name=identity.given_name, last_name=identity.family_name)
            )
        if self._publisher is not None:
            # Same event as email registration: Notification sends the
            # welcome email and records the contact for later emails.
            publish_safely(
                self._publisher,
                UserEventType.USER_REGISTERED.value,
                UserEvent(
                    event_type=UserEventType.USER_REGISTERED,
                    user_id=user.id,
                    payload={"email": user.email, "provider": self.provider_type.value},
                ),
            )
