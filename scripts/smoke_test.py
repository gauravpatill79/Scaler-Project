"""End-to-end smoke test against the docker compose stack.

Drives the system only through HTTP and real Kafka, as a client would. Each
scenario runs independently so one broken flow does not hide the state of the
others; any failed step makes the process exit non-zero.

Configuration (environment):
  SMOKE_GATEWAY_URL   API gateway base URL (default http://localhost:8000)
  SMOKE_DIRECT=1      call each service on its own localhost port instead
                      (needs docker-compose.debug.yml)
  SMOKE_ADMIN_EMAIL / SMOKE_ADMIN_PASSWORD
                      ADMIN account for catalog and fulfilment calls
                      (defaults: the development bootstrap admin)
  SMOKE_COMPOSE_FILE  compose file used to read the notification worker log
                      (the password-reset token is only delivered by email)
  SMOKE_TIMEOUT       seconds to wait for asynchronous effects (default 45)
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
TIMEOUT = float(os.getenv("SMOKE_TIMEOUT", "45"))
GATEWAY = None if os.getenv("SMOKE_DIRECT") == "1" else os.getenv("SMOKE_GATEWAY_URL", "http://localhost:8000")
DIRECT = {
    "users": "http://localhost:8001",
    "catalog": "http://localhost:8002",
    "cart": "http://localhost:8003",
    "orders": "http://localhost:8004",
    "payments": "http://localhost:8005",
    "notifications": "http://localhost:8006",
}
# Order totals equal to this amount are declined by the simulated gateway in
# development (PAYMENT_SIMULATOR_DECLINE_AMOUNTS in docker-compose.yml).
DECLINE_PRICE = Decimal(os.getenv("SMOKE_DECLINE_PRICE", "666.00"))


class StepFailed(AssertionError):
    pass


def check(condition, message: str):
    if not condition:
        raise StepFailed(message)
    return condition


def url(service: str, path: str) -> str:
    return (GATEWAY or DIRECT[service]).rstrip("/") + path


class Client:
    def __init__(self) -> None:
        self.http = httpx.Client(timeout=15.0)

    def call(
        self,
        method: str,
        service: str,
        path: str,
        *,
        token: str | None = None,
        expect: int | tuple[int, ...] = (200, 201, 202, 204),
        **kwargs,
    ) -> httpx.Response:
        headers = kwargs.pop("headers", {})
        if token:
            headers["Authorization"] = f"Bearer {token}"
        response = self.http.request(method, url(service, path), headers=headers, **kwargs)
        expected = (expect,) if isinstance(expect, int) else expect
        if response.status_code not in expected:
            raise StepFailed(f"{method} {path} -> {response.status_code} (expected {expected}): {response.text[:400]}")
        return response


def wait_for(description: str, probe, timeout: float = TIMEOUT, interval: float = 1.0):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        try:
            last = probe()
            if last:
                return last
        except (httpx.HTTPError, StepFailed) as exc:
            last = exc
        time.sleep(interval)
    raise StepFailed(f"timed out after {timeout:.0f}s waiting for {description}; last observation: {last!r}")


class Smoke:
    def __init__(self) -> None:
        self.c = Client()
        self.results: list[tuple[str, str, str]] = []
        self.admin_token: str | None = None

    # ------------------------------------------------------------ plumbing
    def step(self, scenario: str, name: str, fn):
        try:
            value = fn()
        except Exception as exc:
            detail = str(exc) if isinstance(exc, StepFailed) else "".join(traceback.format_exception_only(exc)).strip()
            self.results.append((scenario, name, f"FAIL {detail}"))
            print(f"  FAIL  {name}: {detail}")
            raise
        self.results.append((scenario, name, "ok"))
        print(f"  ok    {name}")
        return value

    def scenario(self, name: str, fn) -> None:
        print(f"\n== {name}")
        try:
            fn(name)
        except Exception:
            print(f"  -- scenario '{name}' aborted at the failed step")

    # ------------------------------------------------------------ helpers
    def admin(self) -> str:
        if self.admin_token is None:
            email = os.getenv("SMOKE_ADMIN_EMAIL", "admin@example.com")
            password = os.getenv("SMOKE_ADMIN_PASSWORD", "admin-dev-password-change-me")
            self.admin_token = self.login(email, password)["access_token"]
        return self.admin_token

    def register(self) -> tuple[str, str, str]:
        email = f"smoke-{uuid.uuid4().hex[:10]}@example.com"
        password = "Sm0ke-" + uuid.uuid4().hex[:12]
        body = self.c.call(
            "POST",
            "users",
            "/api/v1/users/register",
            json={"email": email, "password": password, "first_name": "Smoke", "last_name": "Test"},
            expect=201,
        ).json()
        return body["id"], email, password

    def login(self, email: str, password: str, expect=200) -> dict:
        return self.c.call(
            "POST", "users", "/api/v1/users/login", json={"email": email, "password": password}, expect=expect
        ).json()

    def new_customer(self) -> tuple[str, str, str, dict]:
        user_id, email, password = self.register()
        return user_id, email, password, self.login(email, password)

    def create_product(self, price: Decimal, stock: int) -> tuple[str, str]:
        token = self.admin()
        suffix = uuid.uuid4().hex[:8]
        category = self.c.call(
            "POST", "catalog", "/api/v1/categories", token=token, json={"name": f"Smoke Category {suffix}"}, expect=201
        ).json()
        product = self.c.call(
            "POST",
            "catalog",
            "/api/v1/products",
            token=token,
            expect=201,
            json={
                "sku": f"SMK-{suffix}",
                "name": f"Smoketest Gizmo {suffix}",
                "price": str(price),
                "category_id": category["id"],
                "description": "Gizmo used by the smoke test",
                "image_urls": ["https://example.com/gizmo.png"],
                "specifications": {"colour": "teal"},
            },
        ).json()
        if stock:
            self.c.call(
                "PATCH", "catalog", f"/api/v1/products/{product['id']}/stock", token=token, json={"delta": stock}
            )
        self.c.call("POST", "catalog", f"/api/v1/products/{product['id']}/publish", token=token)
        return product["id"], category["id"]

    def product(self, product_id: str) -> dict:
        return self.c.call("GET", "catalog", f"/api/v1/products/{product_id}").json()

    def add_to_cart(self, user_id: str, token: str, product_id: str, quantity: int) -> dict:
        return self.c.call(
            "POST",
            "cart",
            f"/api/v1/carts/{user_id}/items",
            token=token,
            json={"product_id": product_id, "quantity": quantity},
            expect=201,
        ).json()

    def place_order(self, user_id: str, token: str, method: str = "CARD") -> dict:
        return self.c.call(
            "POST",
            "orders",
            f"/api/v1/users/{user_id}/orders",
            token=token,
            expect=201,
            headers={
                "Idempotency-Key": uuid.uuid4().hex,
            },
            json={
                "address": {
                    "line1": "1 Test Street",
                    "city": "Pune",
                    "state": "MH",
                    "postal_code": "411001",
                    "country": "IN",
                },
                "payment_method": method,
            },
        ).json()

    def order(self, order_id: str, token: str) -> dict:
        return self.c.call("GET", "orders", f"/api/v1/orders/{order_id}", token=token).json()

    def wait_order_status(self, order_id: str, token: str, *statuses: str) -> dict:
        return wait_for(
            f"order {order_id} to reach {statuses}",
            lambda: (o := self.order(order_id, token))["status"] in statuses and o,
        )

    def payment_for_order(self, order_id: str, token: str) -> dict:
        return self.c.call("GET", "payments", f"/api/v1/payments/by-order/{order_id}", token=token).json()

    def notification_subjects(self, user_id: str, token: str) -> list[str]:
        rows = self.c.call("GET", "notifications", f"/api/v1/users/{user_id}/notifications", token=token).json()
        return [r["subject"] for r in rows if r["status"] == "SENT"]

    def wait_subject(self, user_id: str, token: str, pattern: str) -> str:
        return wait_for(
            f"a sent notification matching {pattern!r} for user {user_id}",
            lambda: next((s for s in self.notification_subjects(user_id, token) if re.search(pattern, s)), None),
        )

    # ------------------------------------------------------------ scenarios
    def authorization(self, s: str) -> None:
        owner_id, _, _, owner = self.step(s, "customer A", self.new_customer)
        _, _, _, other = self.step(s, "customer B", self.new_customer)
        a, b = owner["access_token"], other["access_token"]
        self.step(s, "admin signs in", self.admin)

        protected = [
            ("GET", "users", f"/api/v1/users/{owner_id}/profile"),
            ("GET", "cart", f"/api/v1/carts/{owner_id}"),
            ("GET", "orders", f"/api/v1/users/{owner_id}/orders"),
            ("GET", "notifications", f"/api/v1/users/{owner_id}/notifications"),
        ]
        for method, service, path in protected:
            self.step(
                s,
                f"{method} {path.replace(owner_id, '{id}')} without a token -> 401",
                lambda m=method, sv=service, p=path: self.c.call(m, sv, p, expect=401),
            )
            self.step(
                s,
                f"{method} {path.replace(owner_id, '{id}')} with another user's token -> 403",
                lambda m=method, sv=service, p=path: self.c.call(m, sv, p, token=b, expect=403),
            )
        self.step(
            s,
            "customer cannot create products -> 403",
            lambda: self.c.call("POST", "catalog", "/api/v1/categories", token=a, json={"name": "Nope"}, expect=403),
        )
        self.step(
            s,
            "customer cannot refund -> 403",
            lambda: self.c.call(
                "POST", "payments", f"/api/v1/payments/by-order/{uuid.uuid4()}/refund", token=a, expect=403
            ),
        )
        self.step(
            s,
            "forged token (wrong secret) -> 401",
            lambda: self.c.call("GET", "cart", f"/api/v1/carts/{owner_id}", token=a[:-4] + "AAAA", expect=401),
        )
        self.step(s, "browsing is public", lambda: self.c.call("GET", "catalog", "/api/v1/categories/tree"))
        if GATEWAY:
            self.step(
                s,
                "internal cart checkout is not routed by the gateway",
                lambda: self.c.call("POST", "cart", f"/api/v1/carts/{owner_id}/checkout", token=a, expect=404),
            )

            def direct_ports_closed():
                for port in range(8001, 8007):
                    try:
                        httpx.get(f"http://localhost:{port}/health", timeout=2)
                    except httpx.TransportError:
                        continue
                    raise StepFailed(f"service port {port} is reachable from the host")
                return True

            self.step(s, "service ports are not published to the host", direct_ports_closed)

    def happy_path(self, s: str) -> None:
        user_id, email, password = self.step(s, "register", self.register)
        tokens = self.step(s, "login", lambda: self.login(email, password))
        token = tokens["access_token"]

        def refresh():
            new = self.c.call(
                "POST", "users", "/api/v1/users/refresh", json={"refresh_token": tokens["refresh_token"]}
            ).json()
            if not new.get("access_token") or new.get("refresh_token") == tokens["refresh_token"]:
                raise StepFailed(f"refresh did not rotate tokens: {new}")
            return new

        tokens = self.step(s, "refresh rotates the refresh token", refresh)
        token = tokens["access_token"]

        product_id, category_id = self.step(
            s, "create category and product, stock 5, publish", lambda: self.create_product(Decimal("249.00"), 5)
        )

        def product_active():
            p = self.product(product_id)
            return check(p["status"] == "ACTIVE" and p["stock_quantity"] == 5, f"product state {p}")

        self.step(s, "product is ACTIVE with stock 5", product_active)

        def search():
            hits = self.c.call(
                "GET", "catalog", "/api/v1/search", params={"q": "smoketset gizmo", "category_id": category_id}
            ).json()
            return any(h["id"] == product_id for h in hits) and hits

        self.step(
            s,
            "search finds it with a typo and category filter (Elasticsearch)",
            lambda: wait_for("product to be searchable", search, timeout=15),
        )

        cart = self.step(s, "add to cart", lambda: self.add_to_cart(user_id, token, product_id, 2))
        self.step(
            s,
            "cart shows price, quantity, subtotal",
            lambda: check(Decimal(str(cart["subtotal"])) == Decimal("498.00"), f"cart {cart}"),
        )
        order = self.step(s, "place order", lambda: self.place_order(user_id, token))
        order_id = order["id"]
        self.step(
            s,
            "order becomes PAID (payment via Kafka)",
            lambda: self.wait_order_status(order_id, token, "PAID", "PROCESSING"),
        )
        self.step(
            s,
            "stock reserved (5 -> 3)",
            lambda: wait_for("stock to drop to 3", lambda: self.product(product_id)["stock_quantity"] == 3),
        )

        def cart_empty():
            c = self.c.call("GET", "cart", f"/api/v1/carts/{user_id}", token=token, expect=(200, 404))
            return c.status_code == 404 or check(not c.json()["items"], f"cart still has items: {c.json()['items']}")

        self.step(s, "cart is empty after checkout", cart_empty)

        def payment_success():
            p = self.payment_for_order(order_id, token)
            check(p["status"] == "SUCCESS" and p["receipt_number"], f"payment {p}")
            return p

        payment = self.step(s, "payment SUCCESS with receipt", payment_success)
        self.step(
            s,
            "receipt endpoint",
            lambda: self.c.call("GET", "payments", f"/api/v1/payments/{payment['id']}/receipt", token=token).json()[
                "receipt_number"
            ],
        )
        self.step(
            s, "order confirmation email sent", lambda: self.wait_subject(user_id, token, r"^Order .* confirmed$")
        )
        self.step(s, "payment receipt email sent", lambda: self.wait_subject(user_id, token, r"^Payment receipt RCPT-"))
        admin = self.admin()
        current = self.order(order_id, token)["status"]
        if current == "PAID":
            self.step(
                s,
                "admin moves order to PROCESSING",
                lambda: self.c.call("POST", "orders", f"/api/v1/orders/{order_id}/processing", token=admin),
            )
        self.step(
            s,
            "ship with tracking number",
            lambda: self.c.call(
                "POST", "orders", f"/api/v1/orders/{order_id}/ship", token=admin, json={"tracking_number": "TRK123"}
            ),
        )

        def tracking():
            t = self.c.call("GET", "orders", f"/api/v1/orders/{order_id}/tracking", token=token).json()
            return check(t["status"] == "SHIPPED" and t["tracking_number"] == "TRK123", f"tracking {t}")

        self.step(s, "tracking shows SHIPPED and TRK123", tracking)
        self.step(
            s, "deliver", lambda: self.c.call("POST", "orders", f"/api/v1/orders/{order_id}/deliver", token=admin)
        )
        self.step(
            s,
            "order history lists the DELIVERED order",
            lambda: check(
                any(
                    o["id"] == order_id and o["status"] == "DELIVERED"
                    for o in self.c.call("GET", "orders", f"/api/v1/users/{user_id}/orders", token=token).json()
                ),
                "order not DELIVERED in history",
            ),
        )
        self.step(
            s,
            "shipped and delivered emails sent",
            lambda: (
                self.wait_subject(user_id, token, r"has shipped$"),
                self.wait_subject(user_id, token, r"was delivered$"),
            ),
        )

    def cancel_path(self, s: str) -> None:
        user_id, _, _, tokens = self.step(s, "new customer", self.new_customer)
        token = tokens["access_token"]
        product_id, _ = self.step(s, "product with stock 4", lambda: self.create_product(Decimal("99.00"), 4))
        self.step(s, "add 1 to cart", lambda: self.add_to_cart(user_id, token, product_id, 1))
        order_id = self.step(s, "place order", lambda: self.place_order(user_id, token))["id"]
        self.step(s, "order paid (PAID or PROCESSING)",
                  lambda: self.wait_order_status(order_id, token, "PAID", "PROCESSING"))
        self.step(
            s,
            "stock reserved (4 -> 3)",
            lambda: wait_for("stock 3", lambda: self.product(product_id)["stock_quantity"] == 3),
        )
        self.step(
            s,
            "customer cancels",
            lambda: self.c.call("POST", "orders", f"/api/v1/orders/{order_id}/cancel", token=token),
        )
        self.step(
            s,
            "payment refunded",
            lambda: wait_for(
                "payment REFUNDED", lambda: self.payment_for_order(order_id, token)["status"] == "REFUNDED"
            ),
        )
        self.step(
            s,
            "stock restored (back to 4)",
            lambda: wait_for("stock 4", lambda: self.product(product_id)["stock_quantity"] == 4),
        )
        self.step(
            s,
            "cancellation and refund emails sent",
            lambda: (
                self.wait_subject(user_id, token, r"was cancelled$"),
                self.wait_subject(user_id, token, r"^Refund issued"),
            ),
        )

    def oversell_path(self, s: str) -> None:
        product_id, _ = self.step(s, "product with stock 1", lambda: self.create_product(Decimal("10.00"), 1))

        def customer_with_last_unit():
            user_id, _, _, tokens = self.new_customer()
            self.add_to_cart(user_id, tokens["access_token"], product_id, 1)
            return user_id, tokens["access_token"]

        buyers = [self.step(s, f"customer {i} adds the last unit", customer_with_last_unit) for i in (1, 2)]

        def checkout_together():
            # Both checkouts run before either reservation is consumed, so
            # both pass the early stock check and stock reservation decides.
            barrier = threading.Barrier(len(buyers))

            def place(buyer):
                barrier.wait(timeout=10)
                return self.c.call(
                    "POST",
                    "orders",
                    f"/api/v1/users/{buyer[0]}/orders",
                    token=buyer[1],
                    expect=(201, 409),
                    headers={"Idempotency-Key": uuid.uuid4().hex},
                    json={
                        "address": {
                            "line1": "1 Test Street",
                            "city": "Pune",
                            "state": "MH",
                            "postal_code": "411001",
                            "country": "IN",
                        },
                        "payment_method": "CARD",
                    },
                )

            with ThreadPoolExecutor(len(buyers)) as pool:
                responses = list(pool.map(place, buyers))
            return [(r.json()["id"], b[1]) for r, b in zip(responses, buyers) if r.status_code == 201]

        orders = self.step(s, "both customers check out at the same time", checkout_together)

        if len(orders) == 1:
            print("  note  the second checkout was rejected early (409); the reservation path was not exercised")
            self.step(s, "the accepted order is paid",
                      lambda: self.wait_order_status(*orders[0], "PAID", "PROCESSING"))
        else:

            def settled():
                statuses = sorted(self.order(o, t)["status"] for o, t in orders)
                return statuses[0] == "CANCELLED" and statuses[1] in ("PAID", "PROCESSING") and statuses

            self.step(
                s,
                "one order PAID, the other auto-CANCELLED by stock reservation",
                lambda: wait_for("both orders settled", settled),
            )
            loser = next((o, t) for o, t in orders if self.order(o, t)["status"] == "CANCELLED")

            def loser_not_charged():
                r = self.c.call(
                    "GET", "payments", f"/api/v1/payments/by-order/{loser[0]}", token=loser[1], expect=(200, 404)
                )
                return r.status_code == 404 or r.json()["status"] in ("REFUNDED", "FAILED")

            self.step(
                s,
                "cancelled order not charged, or refunded",
                lambda: wait_for("loser payment settled", loser_not_charged),
            )
        self.step(
            s,
            "stock is 0, never negative",
            lambda: check((q := self.product(product_id)["stock_quantity"]) == 0, f"stock {q}"),
        )

    def payment_failure_path(self, s: str) -> None:
        user_id, _, _, tokens = self.step(s, "new customer", self.new_customer)
        token = tokens["access_token"]
        product_id, _ = self.step(
            s, f"product priced {DECLINE_PRICE} (simulator declines it)", lambda: self.create_product(DECLINE_PRICE, 3)
        )
        self.step(s, "add to cart", lambda: self.add_to_cart(user_id, token, product_id, 1))
        order_id = self.step(s, "place order", lambda: self.place_order(user_id, token))["id"]
        self.step(s, "order PAYMENT_FAILED", lambda: self.wait_order_status(order_id, token, "PAYMENT_FAILED"))
        self.step(
            s,
            "payment FAILED",
            lambda: check(self.payment_for_order(order_id, token)["status"] == "FAILED", "payment not FAILED"),
        )
        self.step(
            s,
            "stock released (back to 3)",
            lambda: wait_for("stock 3", lambda: self.product(product_id)["stock_quantity"] == 3),
        )
        self.step(s, "payment failed email sent", lambda: self.wait_subject(user_id, token, r"^Payment failed"))

    def catalog_changes_reach_carts(self, s: str) -> None:
        user_id, _, _, tokens = self.step(s, "new customer", self.new_customer)
        token = tokens["access_token"]
        product_id, _ = self.step(s, "product priced 50.00", lambda: self.create_product(Decimal("50.00"), 5))
        self.step(s, "add to cart", lambda: self.add_to_cart(user_id, token, product_id, 1))

        def line():
            items = self.c.call("GET", "cart", f"/api/v1/carts/{user_id}", token=token).json()["items"]
            return next(i for i in items if i["product_id"] == product_id)

        self.step(s, "admin changes the price to 45.00", lambda: self.c.call(
            "PATCH", "catalog", f"/api/v1/products/{product_id}/price", token=self.admin(), json={"price": "45.00"}))
        self.step(s, "cart shows the new price (cart worker, via Kafka)", lambda: wait_for(
            "cart price 45.00", lambda: Decimal(str(line()["price_snapshot"])) == Decimal("45.00")))
        self.step(s, "admin discontinues the product", lambda: self.c.call(
            "POST", "catalog", f"/api/v1/products/{product_id}/discontinue", token=self.admin()))
        self.step(s, "cart flags the line as unavailable", lambda: wait_for(
            "line unavailable", lambda: line()["unavailable_reason"] == "discontinued" and not line()["available"]))

    def password_reset_path(self, s: str) -> None:
        user_id, email, password, tokens = self.step(s, "new customer", self.new_customer)
        self.step(
            s,
            "request reset (202)",
            lambda: self.c.call(
                "POST", "users", "/api/v1/users/password-reset/request", json={"email": email}, expect=202
            ),
        )
        reset_token = self.step(
            s,
            "reset link delivered by email (console backend log)",
            lambda: wait_for("reset email", lambda: self._reset_token_from_log(email)),
        )
        new_password = "N3w-" + uuid.uuid4().hex[:12]
        self.step(
            s,
            "confirm reset",
            lambda: self.c.call(
                "POST",
                "users",
                "/api/v1/users/password-reset/confirm",
                json={"token": reset_token, "new_password": new_password},
            ),
        )
        self.step(
            s,
            "token is single-use",
            lambda: self.c.call(
                "POST",
                "users",
                "/api/v1/users/password-reset/confirm",
                json={"token": reset_token, "new_password": new_password + "x"},
                expect=400,
            ),
        )
        self.step(s, "old password rejected", lambda: self.login(email, password, expect=401))
        self.step(s, "new password accepted", lambda: self.login(email, new_password))
        self.step(
            s,
            "existing refresh token revoked by the reset",
            lambda: self.c.call(
                "POST", "users", "/api/v1/users/refresh", json={"refresh_token": tokens["refresh_token"]}, expect=401
            ),
        )
        self.step(
            s,
            "password changed email sent",
            lambda: self.wait_subject(
                user_id, self.login(email, new_password)["access_token"], r"password was changed$"
            ),
        )

    @staticmethod
    def _reset_token_from_log(email: str) -> str | None:
        compose = os.getenv("SMOKE_COMPOSE_FILE", str(ROOT / "docker-compose.yml"))
        out = subprocess.run(
            ["docker", "compose", "-f", compose, "logs", "--no-log-prefix", "--since", "10m", "notification-consumer"],
            capture_output=True,
            text=True,
            timeout=30,
        ).stdout
        match = None
        for block in out.split("EMAIL from=")[1:]:
            if f"to={email}" in block:
                match = re.search(r"[?&]token=([A-Za-z0-9_\-%]+)", block) or match
        return match.group(1) if match else None

    # ------------------------------------------------------------ main
    def run(self) -> int:
        print(f"Smoke test against {'gateway ' + GATEWAY if GATEWAY else 'direct service ports'}")
        for name, fn in [
            ("authorization", self.authorization),
            ("happy path", self.happy_path),
            ("cancel path", self.cancel_path),
            ("oversell path", self.oversell_path),
            ("payment failure path", self.payment_failure_path),
            ("password reset path", self.password_reset_path),
            ("catalog changes reach carts", self.catalog_changes_reach_carts),
        ]:
            self.scenario(name, fn)
        failed = [r for r in self.results if r[2] != "ok"]
        print(f"\n{len(self.results) - len(failed)} steps passed, {len(failed)} failed")
        for scenario, name, status in failed:
            print(f"  [{scenario}] {name}: {status}")
        return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(Smoke().run())
