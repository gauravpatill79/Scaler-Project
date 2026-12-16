"""Cart worker: the catalog event consumer plus the abandoned-cart job."""
import logging
import os

from app.api.dependencies import get_cart_service
from app.infrastructure.db.database import Database
from app.infrastructure.messaging.consumer_loop import PeriodicJob
from app.infrastructure.messaging.event_consumer import KafkaProductEventConsumer

logging.basicConfig(level=logging.INFO)

if __name__ == "__main__":
    Database.instance().ensure_indexes()
    service = get_cart_service()
    consumer = KafkaProductEventConsumer(cart_service=service)
    PeriodicJob(
        "mark-abandoned-carts",
        float(os.getenv("CART_ABANDON_INTERVAL_SECONDS", "3600")),
        service.mark_abandoned_carts,
        consumer.loop.stop_event,
    ).start()
    consumer.start()
