"""The charge-versus-cancel race against a real MySQL: no customer ends up
charged for a cancelled order and no payment is refunded twice."""
from __future__ import annotations

import random
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import pytest

from app.domain.enums import PaymentStatus
from app.domain.exceptions import OrderAlreadyCancelledError
from app.infrastructure.gateways.payment_gateway import PaymentGatewayFactory
from app.infrastructure.messaging.event_publisher import InMemoryEventPublisher
from app.repository.mysql_repository import MySQLPaymentRepository
from app.services.payment_service import PaymentService

pytestmark = pytest.mark.integration


class _SlowFactory(PaymentGatewayFactory):
    def get_strategy(self, method):
        base = super().get_strategy(method)

        class Slow(type(base)):
            def charge(self, amount, currency, details):
                time.sleep(random.uniform(0, 0.01))
                return super().charge(amount, currency, details)

        return Slow()


def test_charge_versus_cancel(mysql_database):
    random.seed(11)
    repo = MySQLPaymentRepository()
    publisher = InMemoryEventPublisher()
    lock = threading.Lock()

    class LockedPublisher:
        def publish(self, topic, event):
            with lock:
                publisher.publish(topic, event)

    service = PaymentService(repo, _SlowFactory(), LockedPublisher())
    orders = [str(uuid.uuid4()) for _ in range(120)]

    def charge(order_id):
        time.sleep(random.uniform(0, 0.005))
        try:
            service.process_payment(order_id, "u", Decimal("5.00"), "INR", "CARD")
        except OrderAlreadyCancelledError:
            pass

    def cancel(order_id):
        time.sleep(random.uniform(0, 0.005))
        service.handle_order_cancelled(order_id)

    jobs = [(fn, o) for o in orders for fn in (charge, cancel)]
    random.shuffle(jobs)
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda job: job[0](job[1]), jobs))

    charged = [o for o in orders if (p := repo.find_by_order_id(o)) and p.status == PaymentStatus.SUCCESS]
    assert charged == []
    refunded = [e.payload["order_id"] for t, e in publisher.published if t == "payment.refunded"]
    assert len(refunded) == len(set(refunded))
    assert len(refunded) == sum(
        1 for o in orders if (p := repo.find_by_order_id(o)) and p.status == PaymentStatus.REFUNDED
    )


def test_duplicate_order_created_charges_once(mysql_database):
    repo = MySQLPaymentRepository()
    charges = []

    class CountingFactory(PaymentGatewayFactory):
        def get_strategy(self, method):
            base = super().get_strategy(method)

            class Counting(type(base)):
                def charge(self, amount, currency, details):
                    charges.append(1)
                    return super().charge(amount, currency, details)

            return Counting()

    service = PaymentService(repo, CountingFactory(), InMemoryEventPublisher())
    order_id = str(uuid.uuid4())
    barrier = threading.Barrier(8)

    def deliver(_):
        barrier.wait(timeout=10)
        return service.process_payment(order_id, "u", Decimal("5.00"), "INR", "UPI").id

    with ThreadPoolExecutor(8) as pool:
        ids = set(pool.map(deliver, range(8)))
    assert len(ids) == 1 and len(charges) == 1
