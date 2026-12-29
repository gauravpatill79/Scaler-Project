from __future__ import annotations

import json
from datetime import datetime, timezone

from app.domain.enums import NotificationChannel, NotificationStatus
from app.domain.models import Notification, OrderContact, ParkedEvent, UserContact
from app.infrastructure.db.database import Database
from app.repository.interfaces import ContactRepository, NotificationRepository, ParkedEventRepository


def _row_to_notification(row: dict) -> Notification:
    return Notification(
        id=row["id"],
        user_id=row["user_id"],
        channel=NotificationChannel(row["channel"]),
        recipient=row["recipient"],
        event_type=row["event_type"],
        subject=row["subject"],
        body=row["body"],
        status=NotificationStatus(row["status"]),
        attempts=row["attempts"],
        failure_reason=row["failure_reason"],
        contains_secret=bool(row["contains_secret"]),
        dedup_key=row["dedup_key"],
        created_at=row["created_at"],
        sent_at=row["sent_at"],
    )


class MySQLNotificationRepository(NotificationRepository):
    def __init__(self, db: Database | None = None):
        self._db = db or Database.instance()

    def add(self, notification: Notification) -> None:
        query = """
            INSERT INTO notifications (id, user_id, channel, recipient, event_type, subject, body,
                                        status, attempts, failure_reason, contains_secret,
                                        dedup_key, created_at, sent_at)
            VALUES (%(id)s, %(user_id)s, %(channel)s, %(recipient)s, %(event_type)s, %(subject)s, %(body)s,
                    %(status)s, %(attempts)s, %(failure_reason)s, %(contains_secret)s,
                    %(dedup_key)s, %(created_at)s, %(sent_at)s)
        """
        with self._db.connection() as conn:
            cursor = conn.cursor()
            cursor.execute(query, self._params(notification))
            cursor.close()

    def update(self, notification: Notification) -> None:
        query = """
            UPDATE notifications
            SET body = %(body)s, status = %(status)s, attempts = %(attempts)s,
                failure_reason = %(failure_reason)s, sent_at = %(sent_at)s
            WHERE id = %(id)s
        """
        with self._db.connection() as conn:
            cursor = conn.cursor()
            cursor.execute(query, self._params(notification))
            cursor.close()

    @staticmethod
    def _params(notification: Notification) -> dict:
        return {
            "id": notification.id,
            "user_id": notification.user_id,
            "channel": notification.channel.value,
            "recipient": notification.recipient,
            "event_type": notification.event_type,
            "subject": notification.subject,
            "body": notification.body,
            "status": notification.status.value,
            "attempts": notification.attempts,
            "failure_reason": notification.failure_reason,
            "contains_secret": notification.contains_secret,
            "dedup_key": notification.dedup_key,
            "created_at": notification.created_at,
            "sent_at": notification.sent_at,
        }

    def exists_by_dedup_key(self, dedup_key: str) -> bool:
        with self._db.connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT 1 FROM notifications WHERE dedup_key = %s LIMIT 1", (dedup_key,))
            found = cursor.fetchone() is not None
            cursor.close()
        return found

    def find_by_user(self, user_id: str, limit: int = 50, offset: int = 0) -> list[Notification]:
        with self._db.connection() as conn:
            cursor = conn.cursor(dictionary=True)
            cursor.execute(
                "SELECT * FROM notifications WHERE user_id = %s ORDER BY created_at DESC LIMIT %s OFFSET %s",
                (user_id, limit, offset),
            )
            rows = cursor.fetchall()
            cursor.close()
        return [_row_to_notification(r) for r in rows]

    def find_retryable(self, max_attempts: int, limit: int = 50) -> list[Notification]:
        with self._db.connection() as conn:
            cursor = conn.cursor(dictionary=True)
            cursor.execute(
                """SELECT * FROM notifications WHERE status = 'FAILED' AND attempts < %s
                   ORDER BY created_at LIMIT %s""",
                (max_attempts, limit),
            )
            rows = cursor.fetchall()
            cursor.close()
        return [_row_to_notification(r) for r in rows]


class MySQLContactRepository(ContactRepository):
    def __init__(self, db: Database | None = None):
        self._db = db or Database.instance()

    def save_user_contact(self, contact: UserContact) -> None:
        with self._db.connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """INSERT INTO user_contacts (user_id, email) VALUES (%s, %s)
                   ON DUPLICATE KEY UPDATE email = VALUES(email)""",
                (contact.user_id, contact.email),
            )
            cursor.close()

    def find_user_contact(self, user_id: str) -> UserContact | None:
        with self._db.connection() as conn:
            cursor = conn.cursor(dictionary=True)
            cursor.execute("SELECT user_id, email FROM user_contacts WHERE user_id = %s", (user_id,))
            row = cursor.fetchone()
            cursor.close()
        return UserContact(**row) if row else None

    def save_order_contact(self, contact: OrderContact) -> None:
        with self._db.connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """INSERT INTO order_contacts (order_id, user_id) VALUES (%s, %s)
                   ON DUPLICATE KEY UPDATE user_id = VALUES(user_id)""",
                (contact.order_id, contact.user_id),
            )
            cursor.close()

    def find_order_contact(self, order_id: str) -> OrderContact | None:
        with self._db.connection() as conn:
            cursor = conn.cursor(dictionary=True)
            cursor.execute("SELECT order_id, user_id FROM order_contacts WHERE order_id = %s", (order_id,))
            row = cursor.fetchone()
            cursor.close()
        return OrderContact(**row) if row else None


def _row_to_parked(row: dict) -> ParkedEvent:
    parked_at = row["parked_at"]
    return ParkedEvent(
        id=row["id"],
        topic=row["topic"],
        event=json.loads(row["event_json"]),
        waiting_for=row["waiting_for"],
        dedup_key=row["dedup_key"],
        parked_at=parked_at.replace(tzinfo=timezone.utc) if parked_at.tzinfo is None else parked_at,
    )


class MySQLParkedEventRepository(ParkedEventRepository):
    def __init__(self, db: Database | None = None):
        self._db = db or Database.instance()

    def park(self, parked: ParkedEvent) -> bool:
        with self._db.connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """INSERT IGNORE INTO parked_events (id, topic, event_json, waiting_for, dedup_key, parked_at)
                   VALUES (%s, %s, %s, %s, %s, %s)""",
                (parked.id, parked.topic, json.dumps(parked.event), parked.waiting_for, parked.dedup_key,
                 parked.parked_at.astimezone(timezone.utc).replace(tzinfo=None)),
            )
            stored = cursor.rowcount == 1
            cursor.close()
        return stored

    def _select(self, where: str, params: tuple) -> list[ParkedEvent]:
        with self._db.connection() as conn:
            cursor = conn.cursor(dictionary=True)
            cursor.execute(f"SELECT * FROM parked_events {where}", params)
            rows = cursor.fetchall()
            cursor.close()
        return [_row_to_parked(r) for r in rows]

    def find_waiting_for(self, waiting_for: str, limit: int = 100) -> list[ParkedEvent]:
        return self._select("WHERE waiting_for = %s ORDER BY parked_at LIMIT %s", (waiting_for, limit))

    def find_oldest(self, limit: int = 100) -> list[ParkedEvent]:
        return self._select("ORDER BY parked_at LIMIT %s", (limit,))

    def claim(self, parked_id: str) -> bool:
        with self._db.connection() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM parked_events WHERE id = %s", (parked_id,))
            claimed = cursor.rowcount == 1
            cursor.close()
        return claimed

    def purge_parked_before(self, cutoff: datetime) -> int:
        with self._db.connection() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM parked_events WHERE parked_at < %s",
                           (cutoff.astimezone(timezone.utc).replace(tzinfo=None),))
            count = cursor.rowcount
            cursor.close()
        return count
