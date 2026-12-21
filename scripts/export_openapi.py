"""Writes each service's OpenAPI document to docs/openapi/<service>.json.

Each service is imported in its own subprocess because every service's
top-level package is named `app`.

Usage: python scripts/export_openapi.py [--check]
  --check  exit 1 if a committed document differs from the code
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SERVICES = ["user_management_service", "product_catalog_service", "cart_service",
            "order_service", "payment_service", "notification_service"]
OUT = ROOT / "docs" / "openapi"
DUMP = "import json, sys; sys.path.insert(0, '.'); from app.main import app; print(json.dumps(app.openapi(), indent=2))"


def render(service: str) -> str:
    env = {**os.environ, "ENVIRONMENT": "development", "PYTHONDONTWRITEBYTECODE": "1"}
    result = subprocess.run([sys.executable, "-c", DUMP], cwd=ROOT / "ecommerce-platform" / service,
                            capture_output=True, text=True, env=env, check=True)
    return result.stdout


def main() -> int:
    check = "--check" in sys.argv
    OUT.mkdir(parents=True, exist_ok=True)
    stale = []
    for service in SERVICES:
        document = render(service)
        path = OUT / f"{service}.json"
        if check:
            if not path.exists() or path.read_text(encoding="utf-8") != document:
                stale.append(path.name)
        else:
            path.write_bytes(document.encode("utf-8"))
            print(f"wrote {path.relative_to(ROOT)} ({len(json.loads(document)['paths'])} paths)")
    if stale:
        print(f"OpenAPI documents out of date: {stale}; run python scripts/export_openapi.py")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
