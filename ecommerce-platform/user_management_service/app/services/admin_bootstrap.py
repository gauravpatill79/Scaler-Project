"""Creates the first administrator from configuration. Roles cannot be
granted through the public API, so without this there would be no way to
reach the admin endpoints of a fresh installation."""
from __future__ import annotations

import logging
import os

from app.domain.enums import UserRole
from app.domain.exceptions import UserAlreadyExistsError
from app.domain.models import User
from app.infrastructure.security.password_hasher import PasswordHasher
from app.repository.interfaces import UserRepository

logger = logging.getLogger(__name__)

DEV_ADMIN_PASSWORD = "admin-dev-password-change-me"


def check_admin_bootstrap() -> None:
    if os.getenv("ENVIRONMENT", "development") != "development" and (
        os.getenv("ADMIN_BOOTSTRAP_PASSWORD") == DEV_ADMIN_PASSWORD
    ):
        raise RuntimeError("ADMIN_BOOTSTRAP_PASSWORD must not be the development default outside development")


def ensure_admin(users: UserRepository, hasher: PasswordHasher, email: str, password: str) -> User:
    """Idempotent. An existing account with that email is left unchanged
    rather than promoted, so configuration cannot silently elevate a
    customer account."""
    email = email.strip().lower()
    existing = users.find_by_email(email)
    if existing is not None:
        if existing.role != UserRole.ADMIN:
            logger.warning("Bootstrap admin %s exists without the ADMIN role; not promoting it", email)
        return existing
    admin = User(email=email, role=UserRole.ADMIN)
    admin.set_password_hash(hasher.hash(password))
    admin.activate()
    try:
        users.add(admin)
    except UserAlreadyExistsError:
        return users.find_by_email(email)
    logger.info("Created bootstrap administrator %s", email)
    return admin
