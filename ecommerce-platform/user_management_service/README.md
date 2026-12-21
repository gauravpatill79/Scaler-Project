# User Management Service

Accounts, authentication and sessions: PRD 1.1–1.4, 6.1 and 6.2.

## Layers

```
app/
  domain/          entities, enums, exceptions (no framework imports)
  repository/      interfaces + mysql_repository.py (MySQL `user_management_db`)
  infrastructure/  db/, messaging/ (Kafka publisher), security/ (bcrypt, JWT, Google ID-token verifier)
  services/        use cases
  api/             routes, DTOs, dependencies.py (composition root), security.py (token checks)
  main.py          FastAPI app, /health, /ready
migrations/        versioned SQL applied by infra/mysql/migrate.py
tests/             unit/, contract/, integration/ (marked `integration`)
```

## Endpoints

| Method and path | Access | Purpose |
|---|---|---|
| `POST /api/v1/users/register` | public | Email/password registration (409 on a taken email) |
| `POST /api/v1/users/login` | public | `provider` `EMAIL_PASSWORD` (email, password) or `GOOGLE` (id_token). Returns `access_token`, `refresh_token`, `expires_in` |
| `POST /api/v1/users/refresh` | public | Rotates the refresh token; a reused token revokes all the user's sessions |
| `POST /api/v1/users/logout` | public | Revokes the presented refresh token; always 204 |
| `POST /api/v1/users/password-reset/request` | public | Always 202; emails a single-use link valid for 30 minutes |
| `POST /api/v1/users/password-reset/confirm` | public | Sets the password and revokes every session |
| `GET`, `PATCH /api/v1/users/{id}/profile` | owner | Profile details |
| `POST /api/v1/users/{id}/unlock` | admin | Clears a sign-in lockout or suspension |

## Events

**Published:**
- `user.registered`
- `user.profile_updated`
- `user.logged_in`
- `user.password_reset_requested`
- `user.password_reset_completed`

Publishing is best-effort after the database commit. Payloads are in [docs/EVENTS.md](../../docs/EVENTS.md).

## Behaviour worth knowing

- **Tokens.** Access tokens are HS256 JWTs (30 minutes) with the claims `iss` (`ecommerce-user-management`, which the gateway uses to pick the credential), `sub`, `email`, `status` and `role`. Refresh tokens are opaque; only their SHA-256 is stored, in `user_sessions`.
- **Lockout.** Five failed sign-ins lock the account for `LOGIN_LOCKOUT_MINUTES`. The counter is updated in SQL, so concurrent guesses are all counted.
- **Google sign-in.**
  - Tokens are verified with `google-auth` against `GOOGLE_CLIENT_ID`.
  - The first sign-in creates the account and profile and publishes `user.registered`.
  - A Google identity links to an existing account only when Google reports the email verified.
  - Without `GOOGLE_CLIENT_ID`, Google sign-in returns 503.
- **Admin bootstrap.** The first admin comes from `ADMIN_BOOTSTRAP_EMAIL` and `ADMIN_BOOTSTRAP_PASSWORD`, created only if absent and never by promoting an existing account.
- **Duplicate emails.** Registration is a plain INSERT, so a duplicate email can never modify an existing account.

## Patterns

- **Strategy:** `AuthProvider` (email/password, social).
- **Factory:** `UserFactory`.
- **Repository:** interfaces in `repository/interfaces.py`.
- **Singleton:** the connection pool.
- **Adapter:** `GoogleIdTokenVerifier`.
- **Observer:** Kafka events.

## Configuration

`JWT_SECRET` (required outside development, at least 32 bytes), `JWT_ISSUER`, `REFRESH_TOKEN_TTL_DAYS`, `LOGIN_MAX_FAILED_ATTEMPTS`, `LOGIN_LOCKOUT_MINUTES`, `GOOGLE_CLIENT_ID`, `ADMIN_BOOTSTRAP_EMAIL`, `ADMIN_BOOTSTRAP_PASSWORD`, `DB_*`, `DB_POOL_SIZE`, `DB_POOL_TIMEOUT_SECONDS`, `KAFKA_BOOTSTRAP_SERVERS`.

## Run and test

The service runs inside the compose stack (`docker compose up --build -d --wait` at the repository root) and is reached through the gateway at `http://localhost:8000`.

To run its tests in isolation (each service needs its own process, because every service's package is `app`):

```powershell
cd ecommerce-platform\user_management_service
..\..\.venv\Scripts\python.exe -m pytest -q                 # unit + contract
..\..\.venv\Scripts\python.exe -m pytest -q -m integration  # needs the stack
```

`.\scripts\test.ps1` at the repository root creates `.venv` and runs every service.
