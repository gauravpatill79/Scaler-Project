from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone

from app.domain.enums import NotificationChannel, NotificationStatus

REDACTED_BODY = "[redacted]"


def _new_id() -> str:
    return str(uuid.uuid4())


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class UserContact:
    user_id: str
    email: str


@dataclass
class OrderContact:
    order_id: str
    user_id: str


@dataclass
class Notification:
    user_id: str
    recipient: str
    event_type: str
    subject: str
    body: str
    dedup_key: str
    id: str = field(default_factory=_new_id)
    channel: NotificationChannel = NotificationChannel.EMAIL
    status: NotificationStatus = NotificationStatus.PENDING
    attempts: int = 0
    failure_reason: str | None = None
    contains_secret: bool = False
    created_at: datetime = field(default_factory=_utcnow)
    sent_at: datetime | None = None

    def mark_sent(self) -> None:
        self.status = NotificationStatus.SENT
        self.attempts += 1
        self.failure_reason = None
        self.sent_at = _utcnow()
        if self.contains_secret:
            self.body = REDACTED_BODY

    def mark_failed(self, reason: str) -> None:
        self.status = NotificationStatus.FAILED
        self.attempts += 1
        self.failure_reason = reason[:500]

    def can_retry(self, max_attempts: int) -> bool:
        return self.status == NotificationStatus.FAILED and self.attempts < max_attempts
