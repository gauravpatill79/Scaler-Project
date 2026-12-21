"""Generates docs/EVENTS.md from the contract fixtures in contracts/events/,
so the event documentation cannot drift from what the contract tests check.

Usage: python scripts/gen_events_doc.py [--check]
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONTRACTS = ROOT / "contracts" / "events"
OUT = ROOT / "docs" / "EVENTS.md"


def render() -> str:
    contracts = sorted((json.loads(p.read_text(encoding="utf-8")) for p in CONTRACTS.glob("*.json")),
                       key=lambda c: c["topic"])
    lines = [
        "# Event catalog",
        "",
        "Generated from `contracts/events/*.json` by `scripts/gen_events_doc.py`; do not edit by hand.",
        "",
        "Envelope of every event: `event_type`, the entity id (`user_id`, `product_id`, `order_id` or "
        "`payment_id`, which is also the Kafka message key), `payload`, and `occurred_at` (ISO-8601 with offset). "
        "Amounts and prices are decimal strings. A message that a consumer cannot process after 3 attempts is "
        "copied unchanged to `dlq.<consumer group>` with `dlq.*` headers naming its origin and the error.",
        "",
        "| Topic | Publisher | Consumers | Key | Payload fields |",
        "|---|---|---|---|---|",
    ]
    for c in contracts:
        payload = c["example"]["payload"]
        if c["free_form_payload"]:
            fields = "the fields that changed"
        elif payload:
            fields = ", ".join(f"`{k}`" + (" (optional)" if k in c["optional_payload_fields"] else "") for k in payload)
        else:
            fields = "none"
        consumers = ", ".join(c["consumers"]) or "none"
        lines.append(f"| `{c['topic']}` | {c['publisher']} | {consumers} | `{c['key']}` | {fields} |")
    for c in contracts:
        lines += ["", f"## {c['topic']}", "", c["description"], "", "```json",
                  json.dumps(c["example"], indent=2), "```"]
    return "\n".join(lines) + "\n"


def main() -> int:
    document = render()
    if "--check" in sys.argv:
        if not OUT.exists() or OUT.read_text(encoding="utf-8") != document:
            print("docs/EVENTS.md is out of date; run python scripts/gen_events_doc.py")
            return 1
        return 0
    OUT.write_bytes(document.encode("utf-8"))
    print(f"wrote {OUT.relative_to(ROOT)} ({document.count(chr(10) + '## ')} topics)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
