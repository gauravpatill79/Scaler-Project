"""Order-to-Cart calls carry an internal service token that Cart accepts
and that a user token cannot imitate."""
from __future__ import annotations

import jwt
import pytest

from app.infrastructure.clients.cart_client import HttpCartServiceClient

INTERNAL = "internal-test-secret-at-least-32-bytes!"


class Recorder:
    HTTPError = Exception

    def __init__(self, status=200, body=None):
        self.calls = []
        self.status, self.body = status, body or {"items": [{"product_id": "p1", "quantity": 2}]}

    def _respond(self):
        outer = self

        class R:
            status_code = outer.status

            def raise_for_status(self):
                if outer.status >= 400:
                    raise Exception(outer.status)

            def json(self):
                return outer.body
        return R()

    def get(self, url, headers=None, timeout=None):
        self.calls.append(("GET", url, headers))
        return self._respond()

    def post(self, url, headers=None, timeout=None):
        self.calls.append(("POST", url, headers))
        return self._respond()


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("INTERNAL_JWT_SECRET", INTERNAL)
    c = HttpCartServiceClient(base_url="http://cart")
    c._http = Recorder()
    return c


def test_requests_carry_a_valid_service_token(client):
    client.get_cart("u1")
    client.checkout("u1")
    for _, _, headers in client._http.calls:
        claims = jwt.decode(headers["Authorization"][7:], INTERNAL, algorithms=["HS256"], issuer="ecommerce-internal")
        assert claims["role"] == "SERVICE" and claims["exp"] - claims["iat"] <= 60


def test_missing_cart_is_an_empty_cart_not_an_outage(client):
    client._http.status = 404
    assert client.get_cart("u1").items == []
