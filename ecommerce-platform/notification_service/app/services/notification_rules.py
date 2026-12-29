"""
Each consumed topic maps to one NotificationRule: which template to use,
where the recipient comes from, and how the template context is built from
the event. Supporting a new notification is one new rule entry; the
service that processes events never changes (Open/Closed Principle).
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import timedelta
from enum import Enum
from typing import Callable
from urllib.parse import quote

from app.domain.exceptions import TemplateRenderError
from app.domain.templates import EmailTemplate

USER_REGISTERED = "user.registered"
PASSWORD_RESET_REQUESTED = "user.password_reset_requested"
PASSWORD_RESET_COMPLETED = "user.password_reset_completed"
ORDER_CREATED = "order.created"
ORDER_SHIPPED = "order.shipped"
ORDER_DELIVERED = "order.delivered"
ORDER_CANCELLED = "order.cancelled"
PAYMENT_COMPLETED = "payment.completed"
PAYMENT_FAILED = "payment.failed"
PAYMENT_REFUNDED = "payment.refunded"


class RecipientSource(str, Enum):
    """Where the user for an event is identified: user events carry the
    user id directly, order events carry an order id at the top level, and
    payment events carry the order id inside the payload."""

    USER_EVENT = "USER_EVENT"
    ORDER_EVENT = "ORDER_EVENT"
    PAYMENT_EVENT = "PAYMENT_EVENT"


@dataclass(frozen=True)
class NotificationSettings:
    store_name: str = "Ecommerce Platform"
    reset_url_base: str = "http://localhost:3000/reset-password"
    max_delivery_attempts: int = 3
    parked_retention: timedelta = timedelta(hours=72)

    @classmethod
    def from_env(cls) -> "NotificationSettings":
        return cls(
            store_name=os.getenv("STORE_NAME", cls.store_name),
            reset_url_base=os.getenv("PASSWORD_RESET_URL_BASE", cls.reset_url_base),
            max_delivery_attempts=int(os.getenv("MAX_DELIVERY_ATTEMPTS", str(cls.max_delivery_attempts))),
            parked_retention=timedelta(hours=int(os.getenv("PARKED_EVENT_TTL_HOURS", "72"))),
        )


ContextBuilder = Callable[[dict, NotificationSettings], dict]


@dataclass(frozen=True)
class NotificationRule:
    template: EmailTemplate
    source: RecipientSource
    build_context: ContextBuilder


def _base_context(event: dict, settings: NotificationSettings) -> dict:
    payload = event.get("payload", {})
    context = dict(payload)
    context["store_name"] = settings.store_name
    context["order_id"] = event.get("order_id") or payload.get("order_id", "")
    return context


def _order_created_context(event: dict, settings: NotificationSettings) -> dict:
    context = _base_context(event, settings)
    items = context.get("items", [])
    context["items_summary"] = "\n".join(
        f"- {item['name']} x {item['quantity']} at {item['price']}" for item in items
    )
    return context


def _password_reset_context(event: dict, settings: NotificationSettings) -> dict:
    context = _base_context(event, settings)
    token = context.get("reset_token")
    if not token:
        raise TemplateRenderError("reset_token")
    context["reset_link"] = f"{settings.reset_url_base}?token={quote(token, safe='')}"
    return context


def build_rules() -> dict[str, NotificationRule]:
    return {
        USER_REGISTERED: NotificationRule(
            EmailTemplate(
                subject="Welcome to {store_name}",
                body=(
                    "Hello,\n\n"
                    "Your {store_name} account has been created for {email}.\n\n"
                    "Happy shopping!\n{store_name}"
                ),
            ),
            RecipientSource.USER_EVENT,
            _base_context,
        ),
        PASSWORD_RESET_REQUESTED: NotificationRule(
            EmailTemplate(
                subject="Reset your {store_name} password",
                body=(
                    "Hello,\n\n"
                    "We received a request to reset the password for your account.\n"
                    "Use the link below to choose a new password. The link expires soon "
                    "and can be used only once:\n\n{reset_link}\n\n"
                    "If you did not request this, you can ignore this email.\n{store_name}"
                ),
                sensitive=True,
            ),
            RecipientSource.USER_EVENT,
            _password_reset_context,
        ),
        PASSWORD_RESET_COMPLETED: NotificationRule(
            EmailTemplate(
                subject="Your {store_name} password was changed",
                body=(
                    "Hello,\n\nThe password for your account was just changed.\n"
                    "If this was not you, reset your password again and contact support.\n{store_name}"
                ),
            ),
            RecipientSource.USER_EVENT,
            _base_context,
        ),
        ORDER_CREATED: NotificationRule(
            EmailTemplate(
                subject="Order {order_id} confirmed",
                body=(
                    "Hello,\n\nThank you for your order.\n\n"
                    "Order: {order_id}\n"
                    "Items:\n{items_summary}\n\n"
                    "Total: {total_amount} {currency}\n"
                    "Payment method: {payment_method}\n\n"
                    "We will let you know as it progresses.\n{store_name}"
                ),
            ),
            RecipientSource.ORDER_EVENT,
            _order_created_context,
        ),
        ORDER_SHIPPED: NotificationRule(
            EmailTemplate(
                subject="Order {order_id} has shipped",
                body=(
                    "Hello,\n\nYour order {order_id} is on its way.\n"
                    "Tracking number: {tracking_number}\n{store_name}"
                ),
            ),
            RecipientSource.ORDER_EVENT,
            _base_context,
        ),
        ORDER_DELIVERED: NotificationRule(
            EmailTemplate(
                subject="Order {order_id} was delivered",
                body="Hello,\n\nYour order {order_id} has been delivered.\n{store_name}",
            ),
            RecipientSource.ORDER_EVENT,
            _base_context,
        ),
        ORDER_CANCELLED: NotificationRule(
            EmailTemplate(
                subject="Order {order_id} was cancelled",
                body=(
                    "Hello,\n\nYour order {order_id} has been cancelled. "
                    "If you were charged, a refund will follow.\n{store_name}"
                ),
            ),
            RecipientSource.ORDER_EVENT,
            _base_context,
        ),
        PAYMENT_COMPLETED: NotificationRule(
            EmailTemplate(
                subject="Payment receipt {receipt_number}",
                body=(
                    "Hello,\n\nWe received your payment.\n\n"
                    "Receipt: {receipt_number}\n"
                    "Order: {order_id}\n"
                    "Amount: {amount} {currency}\n"
                    "Method: {method}\n"
                    "Reference: {gateway_reference}\n\n{store_name}"
                ),
            ),
            RecipientSource.PAYMENT_EVENT,
            _base_context,
        ),
        PAYMENT_FAILED: NotificationRule(
            EmailTemplate(
                subject="Payment failed for order {order_id}",
                body=(
                    "Hello,\n\nWe could not process the payment for order {order_id}.\n"
                    "Reason: {reason}\n{store_name}"
                ),
            ),
            RecipientSource.PAYMENT_EVENT,
            _base_context,
        ),
        PAYMENT_REFUNDED: NotificationRule(
            EmailTemplate(
                subject="Refund issued for order {order_id}",
                body="Hello,\n\nA refund has been issued for order {order_id}.\n{store_name}",
            ),
            RecipientSource.PAYMENT_EVENT,
            _base_context,
        ),
    }
