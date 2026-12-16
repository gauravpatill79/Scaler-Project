from __future__ import annotations

from datetime import datetime, timezone

from mysql.connector import errorcode
from mysql.connector.errors import IntegrityError

from app.domain.enums import PaymentMethod, PaymentStatus
from app.domain.models import Payment
from app.infrastructure.db.database import Database
from app.repository.interfaces import PaymentRepository


def _row_to_payment(row: dict) -> Payment:
    return Payment(
        id=row["id"],
        order_id=row["order_id"],
        user_id=row["user_id"],
        amount=row["amount"],
        currency=row["currency"],
        method=PaymentMethod(row["method"]),
        status=PaymentStatus(row["status"]),
        gateway_reference=row["gateway_reference"],
        receipt_number=row["receipt_number"],
        failure_reason=row["failure_reason"],
        created_at=_utc(row["created_at"]),
        updated_at=_utc(row["updated_at"]),
    )


def _utc(value: datetime | None) -> datetime | None:
    """DATETIME columns hold UTC but are returned naive (audit item 3)."""
    if value is None or value.tzinfo is not None:
        return value
    return value.replace(tzinfo=timezone.utc)


class MySQLPaymentRepository(PaymentRepository):
    def __init__(self, db: Database | None = None):
        self._db = db or Database.instance()

    def create_pending(self, payment: Payment) -> bool:
        params = {
            "id": payment.id,
            "order_id": payment.order_id,
            "user_id": payment.user_id,
            "amount": payment.amount,
            "currency": payment.currency,
            "method": payment.method.value,
            "status": payment.status.value,
            "created_at": payment.created_at,
            "updated_at": payment.updated_at,
        }
        try:
            with self._db.connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    """INSERT INTO payments (id, order_id, user_id, amount, currency, method, status,
                                             created_at, updated_at)
                       VALUES (%(id)s, %(order_id)s, %(user_id)s, %(amount)s, %(currency)s, %(method)s,
                               %(status)s, %(created_at)s, %(updated_at)s)""",
                    params,
                )
                self._insert_audit(cursor, payment, None)
                cursor.close()
        except IntegrityError as exc:
            if exc.errno == errorcode.ER_DUP_ENTRY:
                return False
            raise
        return True

    def compare_and_set_status(self, payment: Payment, expected: PaymentStatus) -> bool:
        with self._db.connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """UPDATE payments
                   SET status = %s, gateway_reference = %s, receipt_number = %s,
                       failure_reason = %s, updated_at = %s
                   WHERE id = %s AND status = %s""",
                (
                    payment.status.value,
                    payment.gateway_reference,
                    payment.receipt_number,
                    payment.failure_reason,
                    payment.updated_at,
                    payment.id,
                    expected.value,
                ),
            )
            won = cursor.rowcount == 1
            if won:
                self._insert_audit(cursor, payment, expected)
            cursor.close()
        return won

    @staticmethod
    def _insert_audit(cursor, payment: Payment, previous_status: PaymentStatus | None) -> None:
        cursor.execute(
            """INSERT INTO payment_transactions (id, payment_id, from_status, to_status, detail, changed_at)
               VALUES (UUID(), %s, %s, %s, %s, %s)""",
            (
                payment.id,
                previous_status.value if previous_status else None,
                payment.status.value,
                payment.gateway_reference or payment.failure_reason,
                payment.updated_at,
            ),
        )

    def find_pending_before(self, cutoff: datetime, limit: int) -> list[Payment]:
        with self._db.connection() as conn:
            cursor = conn.cursor(dictionary=True)
            cursor.execute(
                "SELECT * FROM payments WHERE status = 'PENDING' AND created_at < %s ORDER BY created_at LIMIT %s",
                (cutoff.astimezone(timezone.utc).replace(tzinfo=None), limit),
            )
            rows = cursor.fetchall()
            cursor.close()
        return [_row_to_payment(r) for r in rows]

    def record_cancellation(self, order_id: str) -> None:
        with self._db.connection() as conn:
            cursor = conn.cursor()
            cursor.execute("INSERT IGNORE INTO order_cancellations (order_id) VALUES (%s)", (order_id,))
            cursor.close()

    def is_cancelled(self, order_id: str) -> bool:
        with self._db.connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT 1 FROM order_cancellations WHERE order_id = %s", (order_id,))
            found = cursor.fetchone() is not None
            cursor.close()
        return found

    def find_by_id(self, payment_id: str) -> Payment | None:
        with self._db.connection() as conn:
            cursor = conn.cursor(dictionary=True)
            cursor.execute("SELECT * FROM payments WHERE id = %s", (payment_id,))
            row = cursor.fetchone()
            cursor.close()
        return _row_to_payment(row) if row else None

    def find_by_order_id(self, order_id: str) -> Payment | None:
        with self._db.connection() as conn:
            cursor = conn.cursor(dictionary=True)
            cursor.execute("SELECT * FROM payments WHERE order_id = %s", (order_id,))
            row = cursor.fetchone()
            cursor.close()
        return _row_to_payment(row) if row else None
