from __future__ import annotations

import copy

from app.domain.enums import NotificationStatus
from app.domain.models import Notification, OrderContact, UserContact
from app.repository.interfaces import ContactRepository, NotificationRepository


class InMemoryNotificationRepository(NotificationRepository):
    def __init__(self):
        self.rows: dict[str, Notification] = {}

    def add(self, notification: Notification) -> None:
        if self.exists_by_dedup_key(notification.dedup_key):
            raise ValueError("duplicate dedup_key")
        self.rows[notification.id] = copy.deepcopy(notification)

    def update(self, notification: Notification) -> None:
        self.rows[notification.id] = copy.deepcopy(notification)

    def exists_by_dedup_key(self, dedup_key: str) -> bool:
        return any(n.dedup_key == dedup_key for n in self.rows.values())

    def find_by_user(self, user_id: str, limit: int = 50, offset: int = 0) -> list[Notification]:
        return [n for n in self.rows.values() if n.user_id == user_id][offset:offset + limit]

    def find_retryable(self, max_attempts: int, limit: int = 50) -> list[Notification]:
        return [n for n in self.rows.values()
                if n.status == NotificationStatus.FAILED and n.attempts < max_attempts][:limit]


class InMemoryContactRepository(ContactRepository):
    def __init__(self):
        self.users: dict[str, UserContact] = {}
        self.orders: dict[str, OrderContact] = {}

    def save_user_contact(self, contact: UserContact) -> None:
        self.users[contact.user_id] = contact

    def find_user_contact(self, user_id: str) -> UserContact | None:
        return self.users.get(user_id)

    def save_order_contact(self, contact: OrderContact) -> None:
        self.orders[contact.order_id] = contact

    def find_order_contact(self, order_id: str) -> OrderContact | None:
        return self.orders.get(order_id)
