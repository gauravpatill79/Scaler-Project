from __future__ import annotations

from abc import ABC, abstractmethod

from datetime import datetime

from app.domain.models import Notification, OrderContact, ParkedEvent, UserContact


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


class ParkedEventRepository(ABC):
    @abstractmethod
    def park(self, parked: ParkedEvent) -> bool:
        """Stores the event unless one with the same dedup key is parked."""

    @abstractmethod
    def find_waiting_for(self, waiting_for: str, limit: int = 100) -> list[ParkedEvent]: ...

    @abstractmethod
    def find_oldest(self, limit: int = 100) -> list[ParkedEvent]: ...

    @abstractmethod
    def claim(self, parked_id: str) -> bool:
        """Removes the parked event; returns whether this caller removed it,
        so two releases of the same event cannot both process it."""

    @abstractmethod
    def purge_parked_before(self, cutoff: datetime) -> int: ...


class ContactRepository(ABC):
    @abstractmethod
    def save_user_contact(self, contact: UserContact) -> None: ...

    @abstractmethod
    def find_user_contact(self, user_id: str) -> UserContact | None: ...

    @abstractmethod
    def save_order_contact(self, contact: OrderContact) -> None: ...

    @abstractmethod
    def find_order_contact(self, order_id: str) -> OrderContact | None: ...
