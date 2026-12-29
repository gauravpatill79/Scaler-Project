from __future__ import annotations

from app.domain.enums import AuthProviderType, UserEventType
from app.domain.exceptions import InvalidCredentialsError
from app.infrastructure.messaging.event_publisher import EventPublisher, UserEvent, publish_safely
from app.services.auth_providers import AuthProvider
from app.services.session_service import SessionService, TokenPair


class AuthService:
    def __init__(self, providers: list[AuthProvider], session_service: SessionService, publisher: EventPublisher):
        self._providers = providers
        self._sessions = session_service
        self._publisher = publisher

    def _resolve_provider(self, provider_type: AuthProviderType) -> AuthProvider:
        for provider in self._providers:
            if provider.supports(provider_type):
                return provider
        raise InvalidCredentialsError()

    def login(
        self,
        provider_type: AuthProviderType,
        credentials: dict,
        user_agent: str | None = None,
        ip_address: str | None = None,
    ) -> TokenPair:
        provider = self._resolve_provider(provider_type)
        user = provider.authenticate(credentials)
        user.ensure_active()

        pair = self._sessions.start(user, user_agent, ip_address)

        publish_safely(
            self._publisher,
            UserEventType.USER_LOGGED_IN.value,
            UserEvent(event_type=UserEventType.USER_LOGGED_IN, user_id=user.id, payload={}),
        )
        return pair
