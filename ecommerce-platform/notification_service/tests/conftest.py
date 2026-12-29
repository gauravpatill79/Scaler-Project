from __future__ import annotations

import pytest

from app.infrastructure.email.email_sender import InMemoryEmailSender
from app.services.notification_rules import NotificationSettings, build_rules
from app.services.notification_service import NotificationService
from tests.fakes import InMemoryContactRepository, InMemoryNotificationRepository, InMemoryParkedEventRepository


@pytest.fixture
def sender():
    return InMemoryEmailSender()


@pytest.fixture
def service(sender):
    return NotificationService(
        InMemoryNotificationRepository(),
        InMemoryContactRepository(),
        sender,
        build_rules(),
        NotificationSettings(),
        InMemoryParkedEventRepository(),
    )
