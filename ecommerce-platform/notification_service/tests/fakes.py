from __future__ import annotations

import copy

from app.domain.enums import NotificationStatus
from app.domain.models import Notification, OrderContact, ParkedEvent, UserContact
from app.repository.interfaces import ContactRepository, NotificationRepository, ParkedEventRepository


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


class InMemoryParkedEventRepository(ParkedEventRepository):
    def __init__(self):
        self.rows: dict[str, ParkedEvent] = {}

    def park(self, parked: ParkedEvent) -> bool:
        if any(p.dedup_key == parked.dedup_key for p in self.rows.values()):
            return False
        self.rows[parked.id] = copy.deepcopy(parked)
        return True

    def find_waiting_for(self, waiting_for: str, limit: int = 100) -> list[ParkedEvent]:
        return [p for p in self.rows.values() if p.waiting_for == waiting_for][:limit]

    def find_oldest(self, limit: int = 100) -> list[ParkedEvent]:
        return sorted(self.rows.values(), key=lambda p: p.parked_at)[:limit]

    def claim(self, parked_id: str) -> bool:
        return self.rows.pop(parked_id, None) is not None

    def purge_parked_before(self, cutoff) -> int:
        old = [k for k, p in self.rows.items() if p.parked_at < cutoff]
        for k in old:
            del self.rows[k]
        return len(old)
