from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime

from app.domain.enums import OrderStatus
from app.domain.models import Order


class OrderRepository(ABC):
    @abstractmethod
    def add(self, order: Order) -> None:
        """Inserts a new order with its items and first history row. Raises
        DuplicateIdempotencyKeyError if the user already used the key."""

    @abstractmethod
    def transition(self, order: Order, previous_status: OrderStatus) -> None:
        """Persists the order's new status and tracking number only if the
        stored status still equals `previous_status`; otherwise raises
        ConcurrentOrderUpdateError. A whole-row save here would let a
        consumer that read a stale status undo a concurrent cancellation."""

    @abstractmethod
    def find_by_id(self, order_id: str) -> Order | None: ...

    @abstractmethod
    def find_by_user(self, user_id: str, limit: int = 50, offset: int = 0) -> list[Order]: ...

    @abstractmethod
    def find_by_idempotency_key(self, user_id: str, key: str) -> Order | None: ...

    @abstractmethod
    def find_pending_payment_before(self, cutoff: datetime, limit: int) -> list[Order]: ...
