from __future__ import annotations

import os
from functools import lru_cache

from app.infrastructure.email.email_sender import ConsoleEmailSender, EmailSender, SesEmailSender
from app.repository.interfaces import ContactRepository, NotificationRepository, ParkedEventRepository
from app.repository.mysql_repository import (
    MySQLContactRepository,
    MySQLNotificationRepository,
    MySQLParkedEventRepository,
)
from app.services.notification_rules import NotificationSettings, build_rules
from app.services.notification_service import NotificationService


@lru_cache
def get_notification_repository() -> NotificationRepository:
    return MySQLNotificationRepository()


@lru_cache
def get_contact_repository() -> ContactRepository:
    return MySQLContactRepository()


@lru_cache
def get_parked_event_repository() -> ParkedEventRepository:
    return MySQLParkedEventRepository()


@lru_cache
def get_email_sender() -> EmailSender:
    backend = os.getenv("EMAIL_BACKEND", "console").lower()
    from_address = os.getenv("EMAIL_FROM_ADDRESS", "no-reply@example.com")
    if backend == "ses":
        return SesEmailSender(from_address, os.getenv("AWS_REGION", "ap-south-1"))
    if backend == "console":
        return ConsoleEmailSender(from_address)
    raise ValueError(f"Unsupported EMAIL_BACKEND '{backend}', expected 'console' or 'ses'")


@lru_cache
def get_settings() -> NotificationSettings:
    return NotificationSettings.from_env()


def get_notification_service() -> NotificationService:
    return NotificationService(
        get_notification_repository(),
        get_contact_repository(),
        get_email_sender(),
        build_rules(),
        get_settings(),
        get_parked_event_repository(),
    )
