from __future__ import annotations

from decimal import Decimal

from mysql.connector import errorcode
from mysql.connector.errors import IntegrityError

from app.domain.enums import HoldStatus, ProductStatus
from app.domain.exceptions import CategoryNotFoundError, DuplicateSkuError
from app.domain.models import Category, Product, ProductImage, ProductSpecification, ReservationOutcome
from app.infrastructure.db.database import Database
from app.repository.interfaces import CategoryRepository, ProductRepository, StockReservationRepository


class MySQLProductRepository(ProductRepository):
    def __init__(self, db: Database | None = None):
        self._db = db or Database.instance()

    # ---- writes ----

    def add(self, product: Product) -> None:
        params = {
            "id": product.id,
            "sku": product.sku,
            "name": product.name,
            "description": product.description,
            "price": product.price,
            "currency": product.currency,
            "category_id": product.category_id,
            "status": product.status.value,
            "stock_quantity": product.stock_quantity,
            "created_at": product.created_at,
            "updated_at": product.updated_at,
        }
        try:
            with self._db.connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    """INSERT INTO products (id, sku, name, description, price, currency,
                                             category_id, status, stock_quantity, created_at, updated_at)
                       VALUES (%(id)s, %(sku)s, %(name)s, %(description)s, %(price)s, %(currency)s,
                               %(category_id)s, %(status)s, %(stock_quantity)s, %(created_at)s, %(updated_at)s)""",
                    params,
                )
                for image in product.images:
                    cursor.execute(
                        """INSERT INTO product_images (id, product_id, url, is_primary, sort_order)
                           VALUES (%s, %s, %s, %s, %s)""",
                        (image.id, product.id, image.url, image.is_primary, image.sort_order),
                    )
                for spec in product.specifications:
                    cursor.execute(
                        """INSERT INTO product_specifications (id, product_id, spec_key, spec_value)
                           VALUES (UUID(), %s, %s, %s)""",
                        (product.id, spec.spec_key, spec.spec_value),
                    )
                cursor.close()
        except IntegrityError as exc:
            if exc.errno == errorcode.ER_DUP_ENTRY:
                raise DuplicateSkuError(product.sku) from exc
            if exc.errno == errorcode.ER_NO_REFERENCED_ROW_2:
                raise CategoryNotFoundError(product.category_id) from exc
            raise

    def _execute_one(self, query: str, params: tuple) -> bool:
        with self._db.connection() as conn:
            cursor = conn.cursor()
            cursor.execute(query, params)
            changed = cursor.rowcount == 1
            cursor.close()
        return changed

    def update_price(self, product_id: str, price: Decimal) -> bool:
        return self._execute_one(
            "UPDATE products SET price = %s, updated_at = UTC_TIMESTAMP() WHERE id = %s", (price, product_id)
        )

    def adjust_stock(self, product_id: str, delta: int) -> bool:
        # stock_quantity is UNSIGNED, so arithmetic that may go negative is
        # done on a SIGNED cast. MySQL evaluates SET assignments left to
        # right, so status is computed from the pre-update quantity.
        return self._execute_one(
            """UPDATE products
               SET status = CASE
                       WHEN status = 'ACTIVE' AND CAST(stock_quantity AS SIGNED) + %s = 0 THEN 'OUT_OF_STOCK'
                       WHEN status = 'OUT_OF_STOCK' AND CAST(stock_quantity AS SIGNED) + %s > 0 THEN 'ACTIVE'
                       ELSE status END,
                   stock_quantity = CAST(stock_quantity AS SIGNED) + %s,
                   updated_at = UTC_TIMESTAMP()
               WHERE id = %s AND CAST(stock_quantity AS SIGNED) + %s >= 0""",
            (delta, delta, delta, product_id, delta),
        )

    def publish(self, product_id: str) -> bool:
        return self._execute_one(
            """UPDATE products
               SET status = IF(stock_quantity > 0, 'ACTIVE', 'OUT_OF_STOCK'), updated_at = UTC_TIMESTAMP()
               WHERE id = %s""",
            (product_id,),
        )

    def discontinue(self, product_id: str) -> bool:
        return self._execute_one(
            "UPDATE products SET status = 'DISCONTINUED', updated_at = UTC_TIMESTAMP() WHERE id = %s",
            (product_id,),
        )

    # ---- reads ----

    def _hydrate(self, conn, row: dict) -> Product:
        cursor = conn.cursor(dictionary=True)

        cursor.execute(
            "SELECT * FROM product_images WHERE product_id = %s ORDER BY sort_order", (row["id"],)
        )
        images = [ProductImage(**img) for img in cursor.fetchall()]

        cursor.execute(
            "SELECT product_id, spec_key, spec_value FROM product_specifications WHERE product_id = %s",
            (row["id"],),
        )
        specs = [ProductSpecification(**s) for s in cursor.fetchall()]
        cursor.close()

        return Product(
            id=row["id"],
            sku=row["sku"],
            name=row["name"],
            description=row["description"] or "",
            price=row["price"],
            currency=row["currency"],
            category_id=row["category_id"],
            status=ProductStatus(row["status"]),
            stock_quantity=row["stock_quantity"],
            images=images,
            specifications=specs,
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def find_by_id(self, product_id: str) -> Product | None:
        with self._db.connection() as conn:
            cursor = conn.cursor(dictionary=True)
            cursor.execute("SELECT * FROM products WHERE id = %s", (product_id,))
            row = cursor.fetchone()
            cursor.close()
            return self._hydrate(conn, row) if row else None

    def find_by_sku(self, sku: str) -> Product | None:
        with self._db.connection() as conn:
            cursor = conn.cursor(dictionary=True)
            cursor.execute("SELECT * FROM products WHERE sku = %s", (sku,))
            row = cursor.fetchone()
            cursor.close()
            return self._hydrate(conn, row) if row else None

    def find_by_category(self, category_id: str, limit: int = 50, offset: int = 0) -> list[Product]:
        with self._db.connection() as conn:
            cursor = conn.cursor(dictionary=True)
            cursor.execute(
                """SELECT * FROM products WHERE category_id = %s AND status != 'DISCONTINUED'
                   ORDER BY created_at DESC LIMIT %s OFFSET %s""",
                (category_id, limit, offset),
            )
            rows = cursor.fetchall()
            cursor.close()
            return [self._hydrate(conn, row) for row in rows]

    def exists_by_sku(self, sku: str) -> bool:
        with self._db.connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT 1 FROM products WHERE sku = %s LIMIT 1", (sku,))
            found = cursor.fetchone() is not None
            cursor.close()
        return found


class MySQLCategoryRepository(CategoryRepository):
    def __init__(self, db: Database | None = None):
        self._db = db or Database.instance()

    def save(self, category: Category) -> None:
        query = """
            INSERT INTO categories (id, name, slug, parent_id)
            VALUES (%(id)s, %(name)s, %(slug)s, %(parent_id)s)
            ON DUPLICATE KEY UPDATE name = VALUES(name), parent_id = VALUES(parent_id)
        """
        with self._db.connection() as conn:
            cursor = conn.cursor()
            cursor.execute(query, vars(category))
            cursor.close()

    def find_by_id(self, category_id: str) -> Category | None:
        with self._db.connection() as conn:
            cursor = conn.cursor(dictionary=True)
            cursor.execute(
                "SELECT id, name, slug, parent_id FROM categories WHERE id = %s", (category_id,)
            )
            row = cursor.fetchone()
            cursor.close()
        return Category(**row) if row else None

    def find_children(self, parent_id: str | None) -> list[Category]:
        with self._db.connection() as conn:
            cursor = conn.cursor(dictionary=True)
            if parent_id is None:
                cursor.execute("SELECT id, name, slug, parent_id FROM categories WHERE parent_id IS NULL")
            else:
                cursor.execute(
                    "SELECT id, name, slug, parent_id FROM categories WHERE parent_id = %s", (parent_id,)
                )
            rows = cursor.fetchall()
            cursor.close()
        return [Category(**row) for row in rows]


class _ReservationFailed(Exception):
    def __init__(self, unavailable: tuple[str, ...]):
        super().__init__(unavailable)
        self.unavailable = unavailable


class MySQLStockReservationRepository(StockReservationRepository):
    """Products are always updated in ascending id order, so two orders that
    contain the same products in different orders take row locks in the
    same sequence and cannot deadlock each other."""

    def __init__(self, db: Database | None = None):
        self._db = db or Database.instance()

    def _existing(self, order_id: str) -> ReservationOutcome:
        with self._db.connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT status FROM stock_order_holds WHERE order_id = %s", (order_id,))
            (status,) = cursor.fetchone()
            cursor.execute("SELECT product_id, quantity FROM stock_order_hold_items WHERE order_id = %s", (order_id,))
            quantities = {pid: qty for pid, qty in cursor.fetchall()}
            cursor.close()
        return ReservationOutcome(order_id, HoldStatus(status), False, quantities)

    def reserve(self, order_id: str, quantities: dict[str, int]) -> ReservationOutcome:
        try:
            with self._db.connection() as conn:
                cursor = conn.cursor()
                # The hold row is inserted first: a concurrent delivery of the
                # same order blocks on this key and then sees the duplicate.
                cursor.execute(
                    "INSERT INTO stock_order_holds (order_id, status) VALUES (%s, 'RESERVED')", (order_id,)
                )
                unavailable = []
                for product_id in sorted(quantities):
                    quantity = quantities[product_id]
                    cursor.execute(
                        """UPDATE products
                           SET status = CASE WHEN stock_quantity - %s = 0 THEN 'OUT_OF_STOCK' ELSE status END,
                               stock_quantity = stock_quantity - %s,
                               updated_at = UTC_TIMESTAMP()
                           WHERE id = %s AND status = 'ACTIVE' AND stock_quantity >= %s""",
                        (quantity, quantity, product_id, quantity),
                    )
                    if cursor.rowcount != 1:
                        unavailable.append(product_id)
                if unavailable:
                    raise _ReservationFailed(tuple(unavailable))
                cursor.executemany(
                    "INSERT INTO stock_order_hold_items (order_id, product_id, quantity) VALUES (%s, %s, %s)",
                    [(order_id, pid, quantities[pid]) for pid in sorted(quantities)],
                )
                cursor.close()
        except IntegrityError as exc:
            if exc.errno == errorcode.ER_DUP_ENTRY:
                return self._existing(order_id)
            raise
        except _ReservationFailed as failed:
            # The reservation transaction was rolled back; the FAILED hold is
            # recorded separately so the order is never reserved later.
            with self._db.connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "INSERT IGNORE INTO stock_order_holds (order_id, status) VALUES (%s, 'FAILED')", (order_id,)
                )
                recorded = cursor.rowcount == 1
                cursor.close()
            if not recorded:
                return self._existing(order_id)
            return ReservationOutcome(order_id, HoldStatus.FAILED, True, {}, failed.unavailable)
        return ReservationOutcome(order_id, HoldStatus.RESERVED, True, dict(quantities))

    def release(self, order_id: str) -> ReservationOutcome:
        for _ in range(2):
            try:
                with self._db.connection() as conn:
                    cursor = conn.cursor()
                    cursor.execute(
                        "SELECT status FROM stock_order_holds WHERE order_id = %s FOR UPDATE", (order_id,)
                    )
                    row = cursor.fetchone()
                    if row is None:
                        cursor.execute(
                            "INSERT INTO stock_order_holds (order_id, status) VALUES (%s, 'RELEASED')", (order_id,)
                        )
                        cursor.close()
                        return ReservationOutcome(order_id, HoldStatus.RELEASED, False)
                    status = HoldStatus(row[0])
                    if status != HoldStatus.RESERVED:
                        cursor.close()
                        return ReservationOutcome(order_id, status, False)
                    cursor.execute(
                        "SELECT product_id, quantity FROM stock_order_hold_items WHERE order_id = %s", (order_id,)
                    )
                    quantities = {pid: qty for pid, qty in cursor.fetchall()}
                    for product_id in sorted(quantities):
                        cursor.execute(
                            """UPDATE products
                               SET status = CASE WHEN status = 'OUT_OF_STOCK' THEN 'ACTIVE' ELSE status END,
                                   stock_quantity = stock_quantity + %s,
                                   updated_at = UTC_TIMESTAMP()
                               WHERE id = %s""",
                            (quantities[product_id], product_id),
                        )
                    cursor.execute(
                        "UPDATE stock_order_holds SET status = 'RELEASED' WHERE order_id = %s", (order_id,)
                    )
                    cursor.close()
                    return ReservationOutcome(order_id, HoldStatus.RELEASED, True, quantities)
            except IntegrityError as exc:
                # A reservation inserted its hold between our SELECT and the
                # tombstone insert; loop once to release what it reserved.
                if exc.errno != errorcode.ER_DUP_ENTRY:
                    raise
        raise RuntimeError(f"could not release stock for order {order_id}")
