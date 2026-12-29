# Same suites as scripts/test.ps1, for bash. Each service is tested in its
# own Python process because every service's top-level package is `app`.
PYTHON ?= .venv/bin/python
SERVICES := user_management_service product_catalog_service cart_service order_service payment_service notification_service

.PHONY: venv lint unit integration smoke test up down

venv:
	test -x $(PYTHON) || python3 -m venv .venv
	$(PYTHON) -m pip install --quiet pytest ruff httpx $(foreach s,$(SERVICES),-r ecommerce-platform/$(s)/requirements.txt)

lint:
	$(PYTHON) -m ruff check ecommerce-platform scripts infra --select E,F,W --line-length 120
	$(PYTHON) scripts/gen_events_doc.py --check
	$(PYTHON) scripts/export_openapi.py --check

unit: lint
	set -e; for s in $(SERVICES); do (cd ecommerce-platform/$$s && ../../$(PYTHON) -m pytest -q); done

integration:
	set -e; for s in $(SERVICES); do (cd ecommerce-platform/$$s && ../../$(PYTHON) -m pytest -q -m integration || [ $$? -eq 5 ]); done

smoke:
	$(PYTHON) scripts/smoke_test.py

test: unit integration smoke

up:
	docker compose up --build -d --wait

down:
	docker compose down
