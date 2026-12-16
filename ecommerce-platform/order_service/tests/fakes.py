from __future__ import annotations

import copy
import threading

from app.domain.enums import OrderStatus
from app.domain.exceptions import ConcurrentOrderUpdateError, DuplicateIdempotencyKeyError
from app.domain.models import Order
from app.repository.interfaces import OrderRepository


class InMemoryOrderRepository(OrderRepository):
    def __init__(self):
        self._lock = threading.Lock()
        self.orders: dict[str, Order] = {}
        self.keys: dict[tuple[str, str], str] = {}
        self.history: list[tuple[str, str | None, str]] = []

    def add(self, order: Order) -> None:
        with self._lock:
            if order.idempotency_key:
                key = (order.user_id, order.idempotency_key)
                if key in self.keys:
                    raise DuplicateIdempotencyKeyError(order.user_id, order.idempotency_key)
                self.keys[key] = order.id
            self.orders[order.id] = copy.deepcopy(order)
            self.history.append((order.id, None, order.status.value))

    def transition(self, order: Order, previous_status: OrderStatus) -> None:
        with self._lock:
            stored = self.orders[order.id]
            if stored.status != previous_status:
                raise ConcurrentOrderUpdateError(order.id, previous_status.value, stored.status.value)
            self.orders[order.id] = copy.deepcopy(order)
            self.history.append((order.id, previous_status.value, order.status.value))

    def find_by_id(self, order_id: str) -> Order | None:
        with self._lock:
            o = self.orders.get(order_id)
            return copy.deepcopy(o) if o else None

    def find_by_user(self, user_id: str, limit: int = 50, offset: int = 0) -> list[Order]:
        return [copy.deepcopy(o) for o in self.orders.values() if o.user_id == user_id][offset:offset + limit]

    def find_pending_payment_before(self, cutoff, limit):
        with self._lock:
            rows = [o for o in self.orders.values()
                    if o.status == OrderStatus.PENDING_PAYMENT and o.created_at < cutoff]
            return [copy.deepcopy(o) for o in sorted(rows, key=lambda o: o.created_at)[:limit]]

    def find_by_idempotency_key(self, user_id: str, key: str) -> Order | None:
        order_id = self.keys.get((user_id, key))
        return self.find_by_id(order_id) if order_id else None
