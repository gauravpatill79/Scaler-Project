from __future__ import annotations

from abc import ABC, abstractmethod

from app.domain.models import Notification, OrderContact, UserContact


class NotificationRepository(ABC):
    @abstractmethod
    def add(self, notification: Notification) -> None: ...

    @abstractmethod
    def update(self, notification: Notification) -> None: ...

    @abstractmethod
    def exists_by_dedup_key(self, dedup_key: str) -> bool: ...

    @abstractmethod
    def find_by_user(self, user_id: str, limit: int = 50, offset: int = 0) -> list[Notification]: ...

    @abstractmethod
    def find_retryable(self, max_attempts: int, limit: int = 50) -> list[Notification]: ...


class ContactRepository(ABC):
    @abstractmethod
    def save_user_contact(self, contact: UserContact) -> None: ...

    @abstractmethod
    def find_user_contact(self, user_id: str) -> UserContact | None: ...

    @abstractmethod
    def save_order_contact(self, contact: OrderContact) -> None: ...

    @abstractmethod
    def find_order_contact(self, order_id: str) -> OrderContact | None: ...
