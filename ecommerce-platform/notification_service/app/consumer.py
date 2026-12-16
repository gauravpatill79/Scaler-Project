"""Notification worker: the event consumer plus the parked-event job."""
import logging
import os

from app.api.dependencies import get_notification_service
from app.infrastructure.messaging.consumer_loop import PeriodicJob
from app.infrastructure.messaging.event_consumer import KafkaNotificationEventConsumer

logging.basicConfig(level=logging.INFO)

if __name__ == "__main__":
    service = get_notification_service()
    consumer = KafkaNotificationEventConsumer(notification_service=service)
    PeriodicJob(
        "process-parked-events",
        float(os.getenv("PARKED_EVENT_INTERVAL_SECONDS", "300")),
        service.process_parked,
        consumer.loop.stop_event,
    ).start()
    consumer.start()
