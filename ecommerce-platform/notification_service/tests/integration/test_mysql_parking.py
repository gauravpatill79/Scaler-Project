from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.domain.models import ParkedEvent
from app.repository.mysql_repository import MySQLParkedEventRepository

pytestmark = pytest.mark.integration


def test_park_claim_and_purge(mysql_database):
    repo = MySQLParkedEventRepository()
    key = f"order:{uuid.uuid4()}"
    event = {"order_id": key[6:], "payload": {"tracking_number": "T1"}}
    parked = ParkedEvent("order.shipped", event, key, f"order.shipped:{key}")

    assert repo.park(parked) is True
    assert repo.park(ParkedEvent("order.shipped", event, key, f"order.shipped:{key}")) is False

    [found] = repo.find_waiting_for(key)
    assert (found.event, found.parked_at.tzinfo is not None) == (event, True)
    assert repo.claim(found.id) is True
    assert repo.claim(found.id) is False

    old = ParkedEvent("order.delivered", event, key, f"order.delivered:{key}",
                      parked_at=datetime.now(timezone.utc) - timedelta(hours=80))
    repo.park(old)
    assert repo.purge_parked_before(datetime.now(timezone.utc) - timedelta(hours=72)) == 1
    assert repo.find_waiting_for(key) == []
