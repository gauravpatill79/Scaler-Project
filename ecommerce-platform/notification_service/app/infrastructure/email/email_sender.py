"""
Adapter pattern: NotificationService depends on EmailSender only. SES
specifics (client construction, request shape, error types) stay inside
SesEmailSender, so moving to another provider means a new implementation
and no change to the service.
"""
from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass

from app.domain.exceptions import EmailDeliveryError

logger = logging.getLogger(__name__)


@dataclass
class EmailMessage:
    to_address: str
    subject: str
    body: str


class EmailSender(ABC):
    @abstractmethod
    def send(self, message: EmailMessage) -> None: ...


class SesEmailSender(EmailSender):
    def __init__(self, from_address: str, region: str):
        import boto3
        from botocore.exceptions import BotoCoreError, ClientError

        self._client = boto3.client("ses", region_name=region)
        self._from_address = from_address
        self._errors = (BotoCoreError, ClientError)

    def send(self, message: EmailMessage) -> None:
        try:
            self._client.send_email(
                Source=self._from_address,
                Destination={"ToAddresses": [message.to_address]},
                Message={
                    "Subject": {"Data": message.subject, "Charset": "UTF-8"},
                    "Body": {"Text": {"Data": message.body, "Charset": "UTF-8"}},
                },
            )
        except self._errors as exc:
            raise EmailDeliveryError(str(exc)) from exc


class ConsoleEmailSender(EmailSender):
    """Writes the message to the log instead of sending it. Intended for
    local runs without AWS credentials; message bodies, including password
    reset links, appear in the log output."""

    def __init__(self, from_address: str):
        self._from_address = from_address

    def send(self, message: EmailMessage) -> None:
        logger.info(
            "EMAIL from=%s to=%s subject=%r\n%s",
            self._from_address,
            message.to_address,
            message.subject,
            message.body,
        )


class InMemoryEmailSender(EmailSender):
    def __init__(self):
        self.sent: list[EmailMessage] = []
        self.should_fail = False

    def send(self, message: EmailMessage) -> None:
        if self.should_fail:
            raise EmailDeliveryError("simulated provider outage")
        self.sent.append(message)
