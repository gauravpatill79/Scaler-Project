"""
handle_event is idempotent: each notification carries a dedup key built
from the topic, the entity id, and the event timestamp, so a Kafka
redelivery cannot send the same email twice. A notification row is written
as PENDING before delivery, so an interrupted send leaves an inspectable
record. Delivery failures are recorded on the row and retried through
retry_failed; they never propagate to the consumer loop.

Recipients are resolved from local contact projections populated by
user.registered and order.created events. An event whose recipient cannot
be resolved yet (for example an order.shipped event processed before its
order.created event) is parked with the contact it waits for, and processed
when that contact is recorded. A periodic job retries parked events and
drops those older than the retention window.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from app.domain.exceptions import DomainError
from app.domain.models import Notification, OrderContact, ParkedEvent, UserContact
from app.infrastructure.email.email_sender import EmailMessage, EmailSender
from app.repository.interfaces import ContactRepository, NotificationRepository, ParkedEventRepository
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
        parked: ParkedEventRepository,
    ):
        self._notifications = notifications
        self._contacts = contacts
        self._sender = sender
        self._rules = rules
        self._settings = settings
        self._parked = parked

    @property
    def topics(self) -> list[str]:
        return list(self._rules.keys())

    def handle_event(self, topic: str, event: dict) -> Notification | None:
        recorded = self._record_contacts(topic, event)
        notification = self._notify(topic, event)
        if recorded:
            self._release(recorded)
        return notification

    def _notify(self, topic: str, event: dict) -> Notification | None:
        rule = self._rules.get(topic)
        if rule is None:
            return None

        dedup_key = _dedup_key(topic, event)
        recipient, waiting_for = self._resolve_recipient(rule.source, event)
        if recipient is None:
            if waiting_for is None:
                logger.warning("Dropping %s event with no user or order id: %s", topic, event)
            elif self._parked.park(ParkedEvent(topic, event, waiting_for, dedup_key)):
                logger.info("Parked %s event until %s is known", topic, waiting_for)
            return None
        user_id, email = recipient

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

    def _release(self, waiting_for: str) -> None:
        for parked in self._parked.find_waiting_for(waiting_for):
            if self._parked.claim(parked.id):
                # May park again, waiting for a different contact (an order
                # event that now knows its user but not the user's email).
                self._notify(parked.topic, parked.event)

    def process_parked(self, limit: int = 100) -> str | None:
        """Safety net for events parked after their contact's release scan
        ran, and expiry for contacts that never arrive."""
        cutoff = datetime.now(timezone.utc) - self._settings.parked_retention
        dropped = self._parked.purge_parked_before(cutoff)
        if dropped:
            logger.warning("Dropped %d parked events older than %s without a resolvable recipient",
                           dropped, self._settings.parked_retention)
        delivered = 0
        for parked in self._parked.find_oldest(limit):
            if self._parked.claim(parked.id) and self._notify(parked.topic, parked.event) is not None:
                delivered += 1
        return f"delivered {delivered}, dropped {dropped} parked events" if delivered or dropped else None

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

    def _record_contacts(self, topic: str, event: dict) -> str | None:
        """Returns the contact key this event made known, if any."""
        payload = event.get("payload", {})
        if topic == USER_REGISTERED:
            user_id, email = event.get("user_id"), payload.get("email")
            if user_id and email:
                self._contacts.save_user_contact(UserContact(user_id=user_id, email=email))
                return f"user:{user_id}"
        elif topic == ORDER_CREATED:
            order_id, user_id = event.get("order_id"), payload.get("user_id")
            if order_id and user_id:
                self._contacts.save_order_contact(OrderContact(order_id=order_id, user_id=user_id))
                return f"order:{order_id}"
        return None

    def _resolve_recipient(
        self, source: RecipientSource, event: dict
    ) -> tuple[tuple[str, str] | None, str | None]:
        """Returns ((user_id, email), None) when resolvable, otherwise
        (None, the contact key to wait for), or (None, None) if the event
        carries no id to wait on."""
        payload = event.get("payload", {})

        if source == RecipientSource.USER_EVENT:
            user_id = event.get("user_id")
            if not user_id:
                return None, None
            email = payload.get("email")
            if email:
                return (user_id, email), None
        else:
            order_id = event.get("order_id") if source == RecipientSource.ORDER_EVENT else payload.get("order_id")
            if not order_id:
                return None, None
            order_contact = self._contacts.find_order_contact(order_id)
            if order_contact is None:
                return None, f"order:{order_id}"
            user_id = order_contact.user_id

        user_contact = self._contacts.find_user_contact(user_id)
        return ((user_id, user_contact.email), None) if user_contact else (None, f"user:{user_id}")
