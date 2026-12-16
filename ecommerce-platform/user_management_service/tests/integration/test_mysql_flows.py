"""Flows that failed only against a real MySQL: naive DATETIMEs (item 3),
the profile row's extra column (H1), and races that need real row locks."""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from app.domain.enums import AuthProviderType
from app.domain.exceptions import InvalidOrExpiredTokenError, InvalidRefreshTokenError, UserAlreadyExistsError
from app.infrastructure.messaging.event_publisher import InMemoryEventPublisher
from app.infrastructure.security.password_hasher import BcryptPasswordHasher
from app.infrastructure.security.token_service import JWTTokenService
from app.repository.mysql_repository import (
    MySQLPasswordResetRepository,
    MySQLSessionRepository,
    MySQLSocialAccountRepository,
    MySQLUserProfileRepository,
    MySQLUserRepository,
)
from app.services.auth_providers import EmailPasswordAuthProvider
from app.services.auth_service import AuthService
from app.services.password_reset_service import PasswordResetService
from app.services.session_service import SessionService
from app.services.user_service import UserService

pytestmark = pytest.mark.integration

# Below the pool size of 10: the pool raises instead of waiting when empty.
WORKERS = 8


@pytest.fixture
def svc(mysql_database):
    users, sessions = MySQLUserRepository(), MySQLSessionRepository()
    hasher = BcryptPasswordHasher(rounds=4)
    publisher = InMemoryEventPublisher()
    session_service = SessionService(users, sessions, JWTTokenService(secret="integration-secret-at-least-32-bytes"))

    class S:
        pass

    s = S()
    s.users, s.sessions, s.session_service = users, sessions, session_service
    s.user = UserService(users, MySQLUserProfileRepository(), hasher, publisher)
    s.auth = AuthService([EmailPasswordAuthProvider(users, hasher)], session_service, publisher)
    s.reset = PasswordResetService(users, MySQLPasswordResetRepository(), hasher, publisher, sessions)
    s.social = MySQLSocialAccountRepository()
    s.hasher = hasher
    return s


def _email(tag: str) -> str:
    import uuid

    return f"{tag}-{uuid.uuid4().hex[:8]}@example.com"


def _login(svc, email, password):
    return svc.auth.login(AuthProviderType.EMAIL_PASSWORD, {"email": email, "password": password})


def test_profile_read_and_update(svc):
    user = svc.user.register(_email("profile"), "password-1", "Ana", "Lee")
    assert svc.user.get_profile(user.id).first_name == "Ana"
    svc.user.update_profile(user.id, city="Pune")
    assert svc.user.get_profile(user.id).city == "Pune"


def test_password_reset_flow_revokes_sessions(svc):
    email = _email("reset")
    svc.user.register(email, "old-password")
    pair = _login(svc, email, "old-password")

    raw = svc.reset.request_reset(email)
    svc.reset.confirm_reset(raw, "new-password")

    with pytest.raises(InvalidOrExpiredTokenError):
        svc.reset.confirm_reset(raw, "another-password")
    with pytest.raises(InvalidRefreshTokenError):
        svc.session_service.refresh(pair.refresh_token)
    assert _login(svc, email, "new-password").access_token


def test_concurrent_refresh_with_one_token_has_one_winner(svc):
    email = _email("refresh")
    svc.user.register(email, "password-1")
    pair = _login(svc, email, "password-1")
    barrier = threading.Barrier(WORKERS)

    def refresh():
        barrier.wait(timeout=10)
        try:
            return svc.session_service.refresh(pair.refresh_token)
        except InvalidRefreshTokenError:
            return None

    with ThreadPoolExecutor(WORKERS) as pool:
        results = list(pool.map(lambda _: refresh(), range(WORKERS)))
    assert sum(r is not None for r in results) == 1


def test_concurrent_registration_with_one_email_keeps_the_first_password(svc):
    email = _email("race")
    barrier = threading.Barrier(WORKERS)

    def register(i):
        barrier.wait(timeout=10)
        try:
            svc.user.register(email, f"password-{i}")
            return i
        except UserAlreadyExistsError:
            return None

    with ThreadPoolExecutor(WORKERS) as pool:
        winners = [r for r in pool.map(register, range(WORKERS)) if r is not None]
    assert len(winners) == 1
    stored = svc.users.find_by_email(email)
    assert svc.hasher.verify(f"password-{winners[0]}", stored.password_hash)


def test_concurrent_reset_confirms_have_one_winner(svc):
    email = _email("resetrace")
    svc.user.register(email, "old-password")
    raw = svc.reset.request_reset(email)
    barrier = threading.Barrier(WORKERS)

    def confirm(i):
        barrier.wait(timeout=10)
        try:
            svc.reset.confirm_reset(raw, f"new-password-{i}")
            return i
        except InvalidOrExpiredTokenError:
            return None

    with ThreadPoolExecutor(WORKERS) as pool:
        winners = [r for r in pool.map(confirm, range(WORKERS)) if r is not None]
    assert len(winners) == 1


def test_concurrent_failed_logins_are_all_counted_and_lock(svc):
    from app.domain.exceptions import AccountLockedError, InvalidCredentialsError

    email = _email("lock")
    user = svc.user.register(email, "password-1")
    barrier = threading.Barrier(4)

    def guess(_):
        barrier.wait(timeout=10)
        try:
            _login(svc, email, "wrong-guess")
        except (InvalidCredentialsError, AccountLockedError):
            pass

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(guess, range(4)))
    assert svc.users.find_by_id(user.id).failed_login_attempts == 4

    with pytest.raises(InvalidCredentialsError):
        _login(svc, email, "wrong-guess")
    locked = svc.users.find_by_id(user.id)
    assert locked.locked_until is not None and locked.status.value == "ACTIVE"
    with pytest.raises(AccountLockedError):
        _login(svc, email, "password-1")

    svc.users.unlock(user.id)
    assert _login(svc, email, "password-1").access_token


def test_more_concurrent_requests_than_connections_wait_instead_of_failing(mysql_database):
    """Audit N4: the pool used to raise 'pool exhausted' immediately."""
    from app.infrastructure.db.database import Database

    db = Database(pool_size=4)
    barrier = threading.Barrier(16)

    def query(_):
        barrier.wait(timeout=10)
        with db.connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT SLEEP(0.05)")
            cursor.fetchall()
            cursor.close()
        return True

    with ThreadPoolExecutor(16) as pool:
        assert all(pool.map(query, range(16)))
