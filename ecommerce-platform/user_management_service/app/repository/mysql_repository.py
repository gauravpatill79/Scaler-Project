from __future__ import annotations

from datetime import datetime, timezone

from mysql.connector import errorcode
from mysql.connector.errors import IntegrityError

from app.domain.enums import AuthProviderType, UserRole, UserStatus
from app.domain.exceptions import SocialAccountAlreadyLinkedError, UserAlreadyExistsError
from app.domain.models import PasswordResetToken, SocialAccount, User, UserProfile, UserSession
from app.infrastructure.db.database import Database
from app.repository.interfaces import (
    PasswordResetRepository,
    SessionRepository,
    SocialAccountRepository,
    UserProfileRepository,
    UserRepository,
)

_PROFILE_FIELDS = (
    "user_id", "first_name", "last_name", "avatar_url", "date_of_birth", "address_line1",
    "address_line2", "city", "state", "postal_code", "country",
)


def _utc(value: datetime | None) -> datetime | None:
    """DATETIME columns hold UTC (the server runs at +00:00 and the code
    writes UTC) but come back naive; the domain compares against aware UTC
    times, so every datetime read from MySQL is tagged here."""
    if value is None or value.tzinfo is not None:
        return value
    return value.replace(tzinfo=timezone.utc)


def _row_to_user(row: dict) -> User:
    return User(
        id=row["id"],
        email=row["email"],
        password_hash=row["password_hash"],
        status=UserStatus(row["status"]),
        role=UserRole(row["role"]),
        failed_login_attempts=row["failed_login_attempts"],
        locked_until=_utc(row["locked_until"]),
        last_login_at=_utc(row["last_login_at"]),
        created_at=_utc(row["created_at"]),
        updated_at=_utc(row["updated_at"]),
    )


def _row_to_profile(row: dict) -> UserProfile:
    return UserProfile(**{name: row[name] for name in _PROFILE_FIELDS})


def _row_to_reset_token(row: dict) -> PasswordResetToken:
    return PasswordResetToken(
        id=row["id"],
        user_id=row["user_id"],
        token_hash=row["token_hash"],
        expires_at=_utc(row["expires_at"]),
        used=bool(row["used"]),
        created_at=_utc(row["created_at"]),
    )


def _row_to_session(row: dict) -> UserSession:
    return UserSession(
        id=row["id"],
        user_id=row["user_id"],
        refresh_token_hash=row["refresh_token_hash"],
        expires_at=_utc(row["expires_at"]),
        revoked=bool(row["revoked"]),
        user_agent=row["user_agent"],
        ip_address=row["ip_address"],
        created_at=_utc(row["created_at"]),
    )


class MySQLUserRepository(UserRepository):
    def __init__(self, db: Database | None = None):
        self._db = db or Database.instance()

    @staticmethod
    def _params(user: User) -> dict:
        return {
            "id": user.id,
            "email": user.email,
            "password_hash": user.password_hash,
            "status": user.status.value,
            "role": user.role.value,
            "failed_login_attempts": user.failed_login_attempts,
            "last_login_at": user.last_login_at,
            "created_at": user.created_at,
            "updated_at": user.updated_at,
        }

    def add(self, user: User) -> None:
        # A plain INSERT: an upsert here would, on a duplicate email, update
        # the existing account's password hash instead of failing.
        query = """
            INSERT INTO users (id, email, password_hash, status, role, failed_login_attempts,
                                last_login_at, created_at, updated_at)
            VALUES (%(id)s, %(email)s, %(password_hash)s, %(status)s, %(role)s, %(failed_login_attempts)s,
                    %(last_login_at)s, %(created_at)s, %(updated_at)s)
        """
        try:
            with self._db.connection() as conn:
                cursor = conn.cursor()
                cursor.execute(query, self._params(user))
                cursor.close()
        except IntegrityError as exc:
            if exc.errno == errorcode.ER_DUP_ENTRY:
                raise UserAlreadyExistsError(user.email) from exc
            raise

    def save(self, user: User) -> None:
        query = """
            UPDATE users
            SET password_hash = %(password_hash)s, status = %(status)s, updated_at = %(updated_at)s
            WHERE id = %(id)s
        """
        with self._db.connection() as conn:
            cursor = conn.cursor()
            cursor.execute(query, self._params(user))
            cursor.close()

    def find_by_id(self, user_id: str) -> User | None:
        with self._db.connection() as conn:
            cursor = conn.cursor(dictionary=True)
            cursor.execute("SELECT * FROM users WHERE id = %s", (user_id,))
            row = cursor.fetchone()
            cursor.close()
        return _row_to_user(row) if row else None

    def find_by_email(self, email: str) -> User | None:
        with self._db.connection() as conn:
            cursor = conn.cursor(dictionary=True)
            cursor.execute("SELECT * FROM users WHERE email = %s", (email,))
            row = cursor.fetchone()
            cursor.close()
        return _row_to_user(row) if row else None

    def exists_by_email(self, email: str) -> bool:
        with self._db.connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT 1 FROM users WHERE email = %s LIMIT 1", (email,))
            found = cursor.fetchone() is not None
            cursor.close()
        return found

    def _execute(self, query: str, params: tuple) -> None:
        with self._db.connection() as conn:
            cursor = conn.cursor()
            cursor.execute(query, params)
            cursor.close()

    def record_failed_login(self, user_id: str, max_attempts: int, lock_minutes: int) -> None:
        # SET assignments are evaluated left to right, so locked_until is
        # decided from the counter before it is reset.
        self._execute(
            """UPDATE users
               SET locked_until = IF(failed_login_attempts + 1 >= %s,
                                     UTC_TIMESTAMP() + INTERVAL %s MINUTE, locked_until),
                   failed_login_attempts = IF(failed_login_attempts + 1 >= %s, 0, failed_login_attempts + 1),
                   updated_at = UTC_TIMESTAMP()
               WHERE id = %s""",
            (max_attempts, lock_minutes, max_attempts, user_id),
        )

    def record_successful_login(self, user_id: str) -> None:
        self._execute(
            """UPDATE users
               SET failed_login_attempts = 0, locked_until = NULL,
                   last_login_at = UTC_TIMESTAMP(), updated_at = UTC_TIMESTAMP()
               WHERE id = %s""",
            (user_id,),
        )

    def unlock(self, user_id: str) -> None:
        self._execute(
            """UPDATE users
               SET failed_login_attempts = 0, locked_until = NULL,
                   status = IF(status = 'SUSPENDED', 'ACTIVE', status), updated_at = UTC_TIMESTAMP()
               WHERE id = %s""",
            (user_id,),
        )


class MySQLUserProfileRepository(UserProfileRepository):
    def __init__(self, db: Database | None = None):
        self._db = db or Database.instance()

    def save(self, profile: UserProfile) -> None:
        query = """
            INSERT INTO user_profiles (user_id, first_name, last_name, avatar_url,
                                        date_of_birth, address_line1, address_line2,
                                        city, state, postal_code, country)
            VALUES (%(user_id)s, %(first_name)s, %(last_name)s, %(avatar_url)s,
                    %(date_of_birth)s, %(address_line1)s, %(address_line2)s,
                    %(city)s, %(state)s, %(postal_code)s, %(country)s)
            ON DUPLICATE KEY UPDATE
                first_name = VALUES(first_name), last_name = VALUES(last_name),
                avatar_url = VALUES(avatar_url), date_of_birth = VALUES(date_of_birth),
                address_line1 = VALUES(address_line1), address_line2 = VALUES(address_line2),
                city = VALUES(city), state = VALUES(state),
                postal_code = VALUES(postal_code), country = VALUES(country)
        """
        with self._db.connection() as conn:
            cursor = conn.cursor()
            cursor.execute(query, vars(profile))
            cursor.close()

    def find_by_user_id(self, user_id: str) -> UserProfile | None:
        with self._db.connection() as conn:
            cursor = conn.cursor(dictionary=True)
            cursor.execute("SELECT * FROM user_profiles WHERE user_id = %s", (user_id,))
            row = cursor.fetchone()
            cursor.close()
        return _row_to_profile(row) if row else None


class MySQLSocialAccountRepository(SocialAccountRepository):
    def __init__(self, db: Database | None = None):
        self._db = db or Database.instance()

    def save(self, account: SocialAccount) -> None:
        query = """
            INSERT INTO social_accounts (id, user_id, provider, provider_user_id, linked_at)
            VALUES (%(id)s, %(user_id)s, %(provider)s, %(provider_user_id)s, %(linked_at)s)
        """
        params = {**vars(account), "provider": account.provider.value}
        try:
            with self._db.connection() as conn:
                cursor = conn.cursor()
                cursor.execute(query, params)
                cursor.close()
        except IntegrityError as exc:
            if exc.errno == errorcode.ER_DUP_ENTRY:
                raise SocialAccountAlreadyLinkedError(account.provider.value) from exc
            raise

    def find_by_provider_id(self, provider: str, provider_user_id: str) -> SocialAccount | None:
        with self._db.connection() as conn:
            cursor = conn.cursor(dictionary=True)
            cursor.execute(
                "SELECT * FROM social_accounts WHERE provider = %s AND provider_user_id = %s",
                (provider, provider_user_id),
            )
            row = cursor.fetchone()
            cursor.close()
        if row is None:
            return None
        return SocialAccount(
            id=row["id"],
            user_id=row["user_id"],
            provider=AuthProviderType(row["provider"]),
            provider_user_id=row["provider_user_id"],
            linked_at=_utc(row["linked_at"]),
        )


class MySQLPasswordResetRepository(PasswordResetRepository):
    def __init__(self, db: Database | None = None):
        self._db = db or Database.instance()

    def save(self, token: PasswordResetToken) -> None:
        query = """
            INSERT INTO password_reset_tokens (id, user_id, token_hash, expires_at, used, created_at)
            VALUES (%(id)s, %(user_id)s, %(token_hash)s, %(expires_at)s, %(used)s, %(created_at)s)
        """
        with self._db.connection() as conn:
            cursor = conn.cursor()
            cursor.execute(query, vars(token))
            cursor.close()

    def find_valid_by_hash(self, token_hash: str) -> PasswordResetToken | None:
        query = """
            SELECT * FROM password_reset_tokens
            WHERE token_hash = %s AND used = FALSE AND expires_at > UTC_TIMESTAMP()
        """
        with self._db.connection() as conn:
            cursor = conn.cursor(dictionary=True)
            cursor.execute(query, (token_hash,))
            row = cursor.fetchone()
            cursor.close()
        return _row_to_reset_token(row) if row else None

    def mark_used(self, token_id: str) -> bool:
        with self._db.connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "UPDATE password_reset_tokens SET used = TRUE WHERE id = %s AND used = FALSE", (token_id,)
            )
            claimed = cursor.rowcount == 1
            cursor.close()
        return claimed


class MySQLSessionRepository(SessionRepository):
    def __init__(self, db: Database | None = None):
        self._db = db or Database.instance()

    def add(self, session: UserSession) -> None:
        query = """
            INSERT INTO user_sessions (id, user_id, refresh_token_hash, user_agent, ip_address,
                                       expires_at, revoked, created_at)
            VALUES (%(id)s, %(user_id)s, %(refresh_token_hash)s, %(user_agent)s, %(ip_address)s,
                    %(expires_at)s, %(revoked)s, %(created_at)s)
        """
        with self._db.connection() as conn:
            cursor = conn.cursor()
            cursor.execute(query, vars(session))
            cursor.close()

    def find_by_token_hash(self, token_hash: str) -> UserSession | None:
        with self._db.connection() as conn:
            cursor = conn.cursor(dictionary=True)
            cursor.execute("SELECT * FROM user_sessions WHERE refresh_token_hash = %s", (token_hash,))
            row = cursor.fetchone()
            cursor.close()
        return _row_to_session(row) if row else None

    def revoke_if_active(self, session_id: str) -> bool:
        with self._db.connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "UPDATE user_sessions SET revoked = TRUE WHERE id = %s AND revoked = FALSE", (session_id,)
            )
            won = cursor.rowcount == 1
            cursor.close()
        return won

    def revoke_all_for_user(self, user_id: str) -> int:
        with self._db.connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "UPDATE user_sessions SET revoked = TRUE WHERE user_id = %s AND revoked = FALSE", (user_id,)
            )
            count = cursor.rowcount
            cursor.close()
        return count
