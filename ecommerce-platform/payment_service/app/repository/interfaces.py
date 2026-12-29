from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime

from app.domain.enums import PaymentStatus
from app.domain.models import Payment


class PaymentRepository(ABC):
    @abstractmethod
    def find_by_id(self, payment_id: str) -> Payment | None: ...

    @abstractmethod
    def find_by_order_id(self, order_id: str) -> Payment | None: ...

    @abstractmethod
    def create_pending(self, payment: Payment) -> bool:
        """Inserts a new PENDING payment. Returns False, without writing,
        if a payment already exists for the order (unique order_id)."""

    @abstractmethod
    def compare_and_set_status(self, payment: Payment, expected: PaymentStatus) -> bool:
        """Persists `payment` (status and gateway fields) only if the stored
        status still equals `expected`, and writes the audit row in the same
        transaction. Returns whether this caller won the transition."""

    @abstractmethod
    def find_pending_before(self, cutoff: datetime, limit: int) -> list[Payment]: ...

    @abstractmethod
    def record_cancellation(self, order_id: str) -> None: ...

    @abstractmethod
    def is_cancelled(self, order_id: str) -> bool: ...
