"""
Runs as a separate process from the FastAPI app, same rationale as the
consumers in Order Management Service and Payment Service.
"""
import logging

from app.api.dependencies import get_notification_service
from app.infrastructure.messaging.event_consumer import KafkaNotificationEventConsumer

logging.basicConfig(level=logging.INFO)

if __name__ == "__main__":
    consumer = KafkaNotificationEventConsumer(notification_service=get_notification_service())
    consumer.start()
