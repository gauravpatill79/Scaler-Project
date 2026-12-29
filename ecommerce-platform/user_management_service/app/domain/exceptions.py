class DomainError(Exception):
    """Base class for all domain-level errors. Maps to a 4xx HTTP response."""
    http_status: int = 400


class UserAlreadyExistsError(DomainError):
    http_status = 409

    def __init__(self, email: str):
        super().__init__(f"A user with email '{email}' already exists")


class UserNotFoundError(DomainError):
    http_status = 404

    def __init__(self, identifier: str):
        super().__init__(f"User '{identifier}' was not found")


class InvalidCredentialsError(DomainError):
    http_status = 401

    def __init__(self):
        super().__init__("Invalid email or password")


class AccountNotActiveError(DomainError):
    http_status = 403

    def __init__(self, status: str):
        super().__init__(f"Account is not active (current status: {status})")


class AccountLockedError(DomainError):
    http_status = 423

    def __init__(self, locked_until):
        super().__init__(
            f"Too many failed sign-in attempts; try again after {locked_until.isoformat(timespec='seconds')}"
        )


class SocialLoginNotConfiguredError(DomainError):
    http_status = 503

    def __init__(self, provider: str):
        super().__init__(f"Sign-in with {provider} is not configured on this server")


class SocialEmailNotVerifiedError(DomainError):
    http_status = 403

    def __init__(self):
        super().__init__("The social account's email address is not verified by the provider")


class SocialAccountAlreadyLinkedError(DomainError):
    http_status = 409

    def __init__(self, provider: str):
        super().__init__(f"This {provider} account is already linked")


class InvalidOrExpiredTokenError(DomainError):
    http_status = 400

    def __init__(self, token_purpose: str = "token"):
        super().__init__(f"The provided {token_purpose} is invalid or has expired")


class InvalidRefreshTokenError(DomainError):
    http_status = 401

    def __init__(self):
        super().__init__("The refresh token is invalid, expired, or has been revoked")


class WeakPasswordError(DomainError):
    http_status = 422

    def __init__(self, reason: str):
        super().__init__(f"Password does not meet policy: {reason}")
