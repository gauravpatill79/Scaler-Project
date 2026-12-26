"""Authentication and authorization for this service's routes.

The API gateway validates access tokens, but this service verifies them
again itself: a request that reaches it directly on the internal network,
bypassing the gateway, must still be refused. Tokens are HS256 JWTs issued
by User Management and signed with the shared JWT_SECRET.

Cart also accepts internal service tokens (issuer `ecommerce-internal`,
role SERVICE, signed with INTERNAL_JWT_SECRET) for the Order-to-Cart calls,
which are not routed through the gateway.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

import jwt
from fastapi import Depends, Header, HTTPException

DEV_JWT_SECRET = "change-me-in-production"
DEV_INTERNAL_JWT_SECRET = "internal-dev-secret-change-me"
USER_TOKEN_ISSUER = os.getenv("JWT_ISSUER", "ecommerce-user-management")
INTERNAL_TOKEN_ISSUER = "ecommerce-internal"
ROLES = {"CUSTOMER", "ADMIN"}
MIN_SECRET_BYTES = 32


@dataclass(frozen=True)
class Principal:
    subject: str
    role: str

    @property
    def is_admin(self) -> bool:
        return self.role == "ADMIN"

    @property
    def is_service(self) -> bool:
        return self.role == "SERVICE"


def check_secrets(require_internal: bool = True) -> None:
    """Called at import of app.main so a misconfigured deployment fails to
    start instead of accepting tokens signed with a published secret."""
    if os.getenv("ENVIRONMENT", "development") == "development":
        return
    names = ["JWT_SECRET"] + (["INTERNAL_JWT_SECRET"] if require_internal else [])
    for name in names:
        value = os.getenv(name, "")
        if value in ("", DEV_JWT_SECRET, DEV_INTERNAL_JWT_SECRET) or len(value.encode()) < MIN_SECRET_BYTES:
            raise RuntimeError(
                f"{name} must be set to a secret of at least {MIN_SECRET_BYTES} bytes outside development"
            )


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(status_code=401, detail=detail, headers={"WWW-Authenticate": "Bearer"})


def _forbidden(detail: str = "You are not allowed to perform this action") -> HTTPException:
    return HTTPException(status_code=403, detail=detail)


def _bearer(authorization: str | None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise _unauthorized("Missing bearer token")
    return authorization[7:].strip()


def decode_user_token(token: str) -> Principal:
    try:
        claims = jwt.decode(
            token,
            os.getenv("JWT_SECRET", DEV_JWT_SECRET),
            algorithms=["HS256"],
            options={"require": ["exp", "sub"]},
        )
    except jwt.PyJWTError as exc:
        raise _unauthorized("Invalid or expired token") from exc
    # Tokens issued before roles were introduced carry neither `iss` nor
    # `role`; they expire within the 30-minute access TTL and are treated
    # as customer tokens until then.
    if claims.get("iss", USER_TOKEN_ISSUER) != USER_TOKEN_ISSUER:
        raise _unauthorized("Token was not issued by this platform")
    role = claims.get("role", "CUSTOMER")
    if role not in ROLES:
        raise _unauthorized("Token carries an unknown role")
    if claims.get("status", "ACTIVE") != "ACTIVE":
        raise _forbidden("Account is not active")
    return Principal(subject=claims["sub"], role=role)


def decode_token(token: str) -> Principal:
    """Accepts user access tokens and internal service tokens. Internal
    tokens are signed with a separate secret that never leaves the internal
    network, so a user token cannot be turned into a service token."""
    try:
        issuer = jwt.decode(token, options={"verify_signature": False}).get("iss")
    except jwt.PyJWTError as exc:
        raise _unauthorized("Invalid or expired token") from exc
    if issuer != INTERNAL_TOKEN_ISSUER:
        return decode_user_token(token)
    try:
        claims = jwt.decode(
            token,
            os.getenv("INTERNAL_JWT_SECRET", DEV_INTERNAL_JWT_SECRET),
            algorithms=["HS256"],
            issuer=INTERNAL_TOKEN_ISSUER,
            options={"require": ["exp", "sub", "iss"]},
        )
    except jwt.PyJWTError as exc:
        raise _unauthorized("Invalid or expired service token") from exc
    if claims.get("role") != "SERVICE":
        raise _unauthorized("Service token without the SERVICE role")
    return Principal(subject=claims["sub"], role="SERVICE")



def current_principal(authorization: str | None = Header(default=None)) -> Principal:
    return decode_token(_bearer(authorization))


def require_admin(principal: Principal = Depends(current_principal)) -> Principal:
    if not principal.is_admin:
        raise _forbidden("Administrator role required")
    return principal


def ensure_owner(principal: Principal, user_id: str, allow_admin: bool = False) -> None:
    if principal.subject == user_id or (allow_admin and principal.is_admin):
        return
    raise _forbidden("Only the owner can access this resource")


def require_service(principal: Principal = Depends(current_principal)) -> Principal:
    if not principal.is_service:
        raise _forbidden("Internal service token required")
    return principal
