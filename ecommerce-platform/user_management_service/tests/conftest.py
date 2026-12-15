from __future__ import annotations

import pytest

from app.domain.enums import AuthProviderType
from app.infrastructure.messaging.event_publisher import InMemoryEventPublisher
from app.infrastructure.security.token_service import JWTTokenService
from app.services.auth_providers import EmailPasswordAuthProvider, SocialAuthProvider
from app.services.auth_service import AuthService
from app.services.password_reset_service import PasswordResetService
from app.services.session_service import SessionService
from app.services.user_service import UserService
from tests.fakes import (
    FastHasher,
    InMemoryProfileRepository,
    InMemoryResetRepository,
    InMemorySessionRepository,
    InMemorySocialRepository,
    InMemoryUserRepository,
)


class Ctx:
    def __init__(self, publisher=None):
        self.users = InMemoryUserRepository()
        self.profiles = InMemoryProfileRepository()
        self.social = InMemorySocialRepository()
        self.resets = InMemoryResetRepository()
        self.sessions = InMemorySessionRepository()
        self.hasher = FastHasher()
        self.publisher = publisher or InMemoryEventPublisher()
        self.tokens = JWTTokenService(secret="unit-test-secret-at-least-32-bytes-long")
        self.session_service = SessionService(self.users, self.sessions, self.tokens, ttl_days=7)
        self.verified_social: dict[str, tuple[str, str]] = {}
        providers = [
            EmailPasswordAuthProvider(self.users, self.hasher),
            SocialAuthProvider(AuthProviderType.GOOGLE, self.users, self.social, self.verified_social.__getitem__),
        ]
        self.user_service = UserService(self.users, self.profiles, self.hasher, self.publisher)
        self.auth = AuthService(providers, self.session_service, self.publisher)
        self.reset = PasswordResetService(self.users, self.resets, self.hasher, self.publisher, self.sessions)

    def register_and_login(self, email="ana@example.com", password="correct-horse"):
        user = self.user_service.register(email, password)
        return user, self.auth.login(AuthProviderType.EMAIL_PASSWORD, {"email": email, "password": password})


@pytest.fixture
def ctx() -> Ctx:
    return Ctx()


@pytest.fixture
def make_ctx():
    return Ctx
