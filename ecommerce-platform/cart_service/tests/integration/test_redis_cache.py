"""The cart cache against a real Redis (REDIS_HOST, default localhost)."""
from __future__ import annotations

import uuid
from decimal import Decimal

import pytest

from app.domain.models import Cart
from app.infrastructure.cache.redis_cache import RedisCartCache

pytestmark = pytest.mark.integration


def test_round_trip_ttl_and_invalidate():
    cache = RedisCartCache(ttl_seconds=120)
    cache.ping()
    cart = Cart(user_id=f"it-{uuid.uuid4().hex[:8]}")
    cart.add_item("p1", "Phone", Decimal("249.00"), 2)
    cart.items[0].unavailable_reason = "only 1 in stock"
    cart.version = 3

    cache.set(cart)
    loaded = cache.get(cart.user_id)
    assert (loaded.id, loaded.version, loaded.subtotal()) == (cart.id, 3, Decimal("498.00"))
    assert loaded.items[0].unavailable_reason == "only 1 in stock"
    assert 0 < cache._client.ttl(f"cart:{cart.user_id}") <= 120

    cache.invalidate(cart.user_id)
    assert cache.get(cart.user_id) is None
