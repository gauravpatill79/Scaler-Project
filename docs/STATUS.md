# Status

Last updated: 2026-12-21. Branch: `feature/finish-prd` (local only).

## Where things stand

| Phase | Scope | State |
|---|---|---|
| 0 | Audit against the PRD ([AUDIT.md](AUDIT.md)) | Done |
| 1 | Stack runs: compose, readiness, explicit topics, smoke test | Done |
| 2 | Correctness fixes, migrations, sessions, stock reservation, payment race | Done |
| 3 | Gateway, roles, per-service token verification, lockout | Done |
| 4 | Google sign-in, order expiry, payment reconciliation, cart sync, parked notifications, dead-letter topics, pool | Done |
| 5 | Contract tests, test runner, CI file, documentation | Done |

Every PRD item from 1.1 to 6.2 is implemented; see [PRD_TRACEABILITY.md](PRD_TRACEABILITY.md).

## Verification

| Suite | Command | Last result |
|---|---|---|
| Unit and contract (no infrastructure) | `.\scripts\test.ps1` | 166 passed; lint and generated docs up to date |
| Integration (MySQL, MongoDB, Redis, Elasticsearch, Kafka) | `.\scripts\test.ps1 -Suite integration` with the stack up | 25 passed |
| Smoke (HTTP and real Kafka, through the gateway) | `.\scripts\test.ps1 -Suite smoke` | 78 of 78 steps |

Some behaviour was verified by hand against the running stack and is not part of an automated suite:
- a poison message reaching all three dead-letter topics with headers;
- a worker stopping within 3 s of SIGTERM;
- every service refusing to start with default secrets when `ENVIRONMENT=production`.

## Running it

```powershell
docker compose up --build -d --wait
```

- The gateway is at http://localhost:8000. Service ports are not published; add `-f docker-compose.debug.yml` to publish them.
- The development admin is `admin@example.com` with password `admin-dev-password-change-me`. It comes from `ADMIN_BOOTSTRAP_*`, and every service refuses this password outside development.
- With the default `EMAIL_BACKEND=console`, emails are written to the `notification-consumer` log.
- `docker compose down` stops the stack and keeps the data volumes. `down -v` would delete them.

## Open items

| Item | Notes |
|---|---|
| Access-token revocation (audit 13) | Access tokens stay valid until expiry (30 minutes) after logout or a password reset; refresh tokens are revoked at once. Closing this needs a denylist checked by the gateway or the services. |
| Reset token exposure (audit 14) | The raw reset token is in the `user.password_reset_requested` event, and the development console backend logs the link. Kafka ACLs are not configured in compose. |
| Real payment provider | Decision 3: simulated gateways only, with a test mode. Adding a real PSP means implementing `PaymentGatewayStrategy` (`charge`, `refund`, `lookup`). |
| Dead-letter replay | Messages land in `dlq.<group>` with origin headers; there is no replay tool yet. |
| CI | `.github/workflows/ci.yml` exists but has never run: the repository is kept local. |
| Mermaid diagrams | [ARCHITECTURE.md](ARCHITECTURE.md) was written by hand and not rendered locally. |
