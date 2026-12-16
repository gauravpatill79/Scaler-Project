"""Order worker: the payment and stock event consumer plus the unpaid-order
expiry job. A separate process from the API because the consume loop
blocks; runs from the same image with its command overridden."""
import logging
import os

from app.api.dependencies import get_order_service
from app.infrastructure.messaging.consumer_loop import PeriodicJob
from app.infrastructure.messaging.event_consumer import KafkaPaymentEventConsumer

logging.basicConfig(level=logging.INFO)

if __name__ == "__main__":
    service = get_order_service()
    consumer = KafkaPaymentEventConsumer(order_service=service)
    PeriodicJob(
        "expire-unpaid-orders",
        float(os.getenv("ORDER_EXPIRY_INTERVAL_SECONDS", "60")),
        service.expire_unpaid_orders,
        consumer.loop.stop_event,
    ).start()
    consumer.start()
