from __future__ import annotations

import copy
import threading

from app.domain.enums import PaymentStatus
from app.domain.models import Payment
from app.repository.interfaces import PaymentRepository


class InMemoryPaymentRepository(PaymentRepository):
    """Same contract as MySQLPaymentRepository: unique order_id on insert and
    conditional status updates, made atomic with a lock so concurrency
    tests exercise the real decision logic."""

    def __init__(self):
        self._lock = threading.Lock()
        self._by_id: dict[str, Payment] = {}
        self._cancelled: set[str] = set()
        self.audit: list[tuple[str, str | None, str]] = []

    def create_pending(self, payment: Payment) -> bool:
        with self._lock:
            if any(p.order_id == payment.order_id for p in self._by_id.values()):
                return False
            self._by_id[payment.id] = copy.deepcopy(payment)
            self.audit.append((payment.id, None, payment.status.value))
            return True

    def compare_and_set_status(self, payment: Payment, expected: PaymentStatus) -> bool:
        with self._lock:
            stored = self._by_id.get(payment.id)
            if stored is None or stored.status != expected:
                return False
            self._by_id[payment.id] = copy.deepcopy(payment)
            self.audit.append((payment.id, expected.value, payment.status.value))
            return True

    def find_pending_before(self, cutoff, limit):
        with self._lock:
            rows = [p for p in self._by_id.values() if p.status == PaymentStatus.PENDING and p.created_at < cutoff]
            return [copy.deepcopy(p) for p in sorted(rows, key=lambda p: p.created_at)[:limit]]

    def record_cancellation(self, order_id: str) -> None:
        with self._lock:
            self._cancelled.add(order_id)

    def is_cancelled(self, order_id: str) -> bool:
        with self._lock:
            return order_id in self._cancelled

    def find_by_id(self, payment_id: str) -> Payment | None:
        with self._lock:
            p = self._by_id.get(payment_id)
            return copy.deepcopy(p) if p else None

    def find_by_order_id(self, order_id: str) -> Payment | None:
        with self._lock:
            p = next((p for p in self._by_id.values() if p.order_id == order_id), None)
            return copy.deepcopy(p) if p else None
