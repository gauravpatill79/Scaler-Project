"""
handle_event is idempotent: each notification carries a dedup key built
from the topic, the entity id, and the event timestamp, so a Kafka
redelivery cannot send the same email twice. A notification row is written
as PENDING before delivery, so an interrupted send leaves an inspectable
record. Delivery failures are recorded on the row and retried through
retry_failed; they never propagate to the consumer loop.

Recipients are resolved from local contact projections populated by
user.registered and order.created events. An event whose recipient cannot
be resolved (for example an order.shipped event processed before its
order.created event) is logged and dropped.
"""
from __future__ import annotations

import logging

from app.domain.exceptions import DomainError
from app.domain.models import Notification, OrderContact, UserContact
from app.infrastructure.email.email_sender import EmailMessage, EmailSender
from app.repository.interfaces import ContactRepository, NotificationRepository
from app.services.notification_rules import (
    ORDER_CREATED,
    USER_REGISTERED,
    NotificationRule,
    NotificationSettings,
    RecipientSource,
)

logger = logging.getLogger(__name__)


def _dedup_key(topic: str, event: dict) -> str:
    entity_id = event.get("user_id") or event.get("order_id") or event.get("payment_id") or ""
    return f"{topic}:{entity_id}:{event.get('occurred_at', '')}"


class NotificationService:
    def __init__(
        self,
        notifications: NotificationRepository,
        contacts: ContactRepository,
        sender: EmailSender,
        rules: dict[str, NotificationRule],
        settings: NotificationSettings,
    ):
        self._notifications = notifications
        self._contacts = contacts
        self._sender = sender
        self._rules = rules
        self._settings = settings

    @property
    def topics(self) -> list[str]:
        return list(self._rules.keys())

    def handle_event(self, topic: str, event: dict) -> Notification | None:
        self._record_contacts(topic, event)

        rule = self._rules.get(topic)
        if rule is None:
            return None

        recipient = self._resolve_recipient(rule.source, event)
        if recipient is None:
            logger.warning("No recipient could be resolved for %s event: %s", topic, event)
            return None
        user_id, email = recipient

        dedup_key = _dedup_key(topic, event)
        if self._notifications.exists_by_dedup_key(dedup_key):
            logger.info("Notification already created for %s, skipping redelivered event", dedup_key)
            return None

        context = rule.build_context(event, self._settings)
        subject, body = rule.template.render(context)

        notification = Notification(
            user_id=user_id,
            recipient=email,
            event_type=topic,
            subject=subject,
            body=body,
            dedup_key=dedup_key,
            contains_secret=rule.template.sensitive,
        )
        self._notifications.add(notification)
        self._deliver(notification)
        return notification

    def retry_failed(self, limit: int = 50) -> list[Notification]:
        retried = []
        for notification in self._notifications.find_retryable(self._settings.max_delivery_attempts, limit):
            self._deliver(notification)
            retried.append(notification)
        return retried

    def list_for_user(self, user_id: str, limit: int = 50, offset: int = 0) -> list[Notification]:
        return self._notifications.find_by_user(user_id, limit, offset)

    def _deliver(self, notification: Notification) -> None:
        try:
            self._sender.send(
                EmailMessage(
                    to_address=notification.recipient,
                    subject=notification.subject,
                    body=notification.body,
                )
            )
        except DomainError as exc:
            notification.mark_failed(str(exc))
            logger.warning("Delivery failed for notification %s: %s", notification.id, exc)
        except Exception as exc:
            notification.mark_failed(f"Unexpected error: {exc}")
            logger.exception("Unexpected delivery error for notification %s", notification.id)
        else:
            notification.mark_sent()
        self._notifications.update(notification)

    def _record_contacts(self, topic: str, event: dict) -> None:
        payload = event.get("payload", {})
        if topic == USER_REGISTERED:
            user_id, email = event.get("user_id"), payload.get("email")
            if user_id and email:
                self._contacts.save_user_contact(UserContact(user_id=user_id, email=email))
        elif topic == ORDER_CREATED:
            order_id, user_id = event.get("order_id"), payload.get("user_id")
            if order_id and user_id:
                self._contacts.save_order_contact(OrderContact(order_id=order_id, user_id=user_id))

    def _resolve_recipient(self, source: RecipientSource, event: dict) -> tuple[str, str] | None:
        payload = event.get("payload", {})

        if source == RecipientSource.USER_EVENT:
            user_id = event.get("user_id")
            if not user_id:
                return None
            email = payload.get("email")
            if email:
                return user_id, email
        else:
            order_id = event.get("order_id") if source == RecipientSource.ORDER_EVENT else payload.get("order_id")
            if not order_id:
                return None
            order_contact = self._contacts.find_order_contact(order_id)
            if order_contact is None:
                return None
            user_id = order_contact.user_id

        user_contact = self._contacts.find_user_contact(user_id)
        return (user_id, user_contact.email) if user_contact else None
