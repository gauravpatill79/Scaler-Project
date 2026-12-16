"""Payment worker: the order event consumer plus the reconciliation job for
payments stuck in PENDING. A separate process from the API because the
consume loop blocks."""
import logging
import os

from app.api.dependencies import get_payment_service
from app.infrastructure.messaging.consumer_loop import PeriodicJob
from app.infrastructure.messaging.event_consumer import KafkaOrderEventConsumer

logging.basicConfig(level=logging.INFO)

if __name__ == "__main__":
    service = get_payment_service()
    consumer = KafkaOrderEventConsumer(payment_service=service)
    PeriodicJob(
        "reconcile-pending-payments",
        float(os.getenv("PAYMENT_RECONCILE_INTERVAL_SECONDS", "60")),
        service.reconcile_pending,
        consumer.loop.stop_event,
    ).start()
    consumer.start()
