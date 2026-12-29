from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import get_notification_service
from app.api.schemas import NotificationResponse, RetryResultResponse
from app.api.security import Principal, current_principal, ensure_owner, require_admin
from app.domain.enums import NotificationStatus
from app.domain.models import Notification
from app.services.notification_service import NotificationService

router = APIRouter(prefix="/api/v1", tags=["Notifications"])


def _to_response(notification: Notification) -> NotificationResponse:
    return NotificationResponse(
        id=notification.id,
        user_id=notification.user_id,
        channel=notification.channel.value,
        recipient=notification.recipient,
        event_type=notification.event_type,
        subject=notification.subject,
        status=notification.status.value,
        attempts=notification.attempts,
        failure_reason=notification.failure_reason,
        created_at=notification.created_at,
        sent_at=notification.sent_at,
    )


@router.get("/users/{user_id}/notifications", response_model=list[NotificationResponse])
def list_notifications(
    user_id: str,
    limit: int = Query(50, le=100),
    offset: int = 0,
    principal: Principal = Depends(current_principal),
    service: NotificationService = Depends(get_notification_service),
):
    ensure_owner(principal, user_id)
    return [_to_response(n) for n in service.list_for_user(user_id, limit, offset)]


@router.post("/notifications/retry-failed", response_model=RetryResultResponse, dependencies=[Depends(require_admin)])
def retry_failed(service: NotificationService = Depends(get_notification_service)):
    retried = service.retry_failed()
    sent = sum(1 for n in retried if n.status == NotificationStatus.SENT)
    return RetryResultResponse(attempted=len(retried), sent=sent, failed=len(retried) - sent)
