"""Stock reservation worker: a separate process from the API because the
consume loop blocks. Runs from the same image with its command overridden."""
import logging

from app.api.dependencies import get_stock_reservation_service
from app.infrastructure.messaging.event_consumer import KafkaStockEventConsumer

logging.basicConfig(level=logging.INFO)

if __name__ == "__main__":
    KafkaStockEventConsumer(reservation_service=get_stock_reservation_service()).start()
