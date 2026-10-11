from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel


class NotificationResponse(BaseModel):
    id: str
    user_id: str
    channel: str
    recipient: str
    event_type: str
    subject: str
    status: str
    attempts: int
    failure_reason: str | None
    created_at: datetime
    sent_at: datetime | None


class RetryResultResponse(BaseModel):
    attempted: int
    sent: int
    failed: int
