"""Event contracts shared across services. Services cannot import each
other (each has a top-level `app` package), so the JSON fixtures in
contracts/events/ are the contract: producer tests assert that the events
they build conform, and consumer tests feed the examples to their handlers."""
from __future__ import annotations

import copy
import json
from datetime import datetime
from pathlib import Path

CONTRACTS_DIR = Path(__file__).resolve().parents[3] / "contracts" / "events"


def load(topic: str) -> dict:
    return json.loads((CONTRACTS_DIR / f"{topic}.json").read_text(encoding="utf-8"))


def example(topic: str) -> dict:
    return copy.deepcopy(load(topic)["example"])


def topics_published_by(service: str) -> set[str]:
    return {json.loads(p.read_text(encoding="utf-8"))["topic"] for p in CONTRACTS_DIR.glob("*.json")
            if json.loads(p.read_text(encoding="utf-8"))["publisher"] == service}


def topics_consumed_by(service: str) -> set[str]:
    return {json.loads(p.read_text(encoding="utf-8"))["topic"] for p in CONTRACTS_DIR.glob("*.json")
            if service in json.loads(p.read_text(encoding="utf-8"))["consumers"]}


def _json_type(value) -> str:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if value is None:
        return "null"
    return type(value).__name__


def _assert_same_shape(actual: dict, expected: dict, optional: set[str], where: str) -> None:
    missing = set(expected) - optional - set(actual)
    unknown = set(actual) - set(expected)
    assert not missing, f"{where}: missing fields {sorted(missing)}"
    assert not unknown, f"{where}: fields not in the contract {sorted(unknown)}"
    for name, value in actual.items():
        want = expected[name]
        assert _json_type(value) == _json_type(want), (
            f"{where}.{name}: {_json_type(value)} where the contract has {_json_type(want)}")
        if isinstance(want, list) and want and isinstance(want[0], dict):
            for i, item in enumerate(value):
                _assert_same_shape(item, want[0], set(), f"{where}.{name}[{i}]")


def assert_conforms(event: dict, topic: str) -> None:
    contract = load(topic)
    expected = contract["example"]
    assert set(event) == set(expected), f"{topic}: envelope {sorted(event)} != {sorted(expected)}"
    assert event["event_type"] == topic
    assert isinstance(event[contract["key"]], str) and event[contract["key"]]
    assert datetime.fromisoformat(event["occurred_at"]).tzinfo is not None, f"{topic}: occurred_at has no offset"
    if not contract["free_form_payload"]:
        _assert_same_shape(event["payload"], expected["payload"], set(contract["optional_payload_fields"]),
                           f"{topic}.payload")
