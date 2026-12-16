"""Adapter for Google Sign-In: turns a Google ID token into a verified
identity. google-auth checks the token's signature against Google's
published keys, its expiry, its issuer (accounts.google.com) and that its
audience is this application's GOOGLE_CLIENT_ID, so a token minted for
another application is rejected."""
from __future__ import annotations

import os
from dataclasses import dataclass

from app.domain.exceptions import InvalidCredentialsError, SocialLoginNotConfiguredError


@dataclass(frozen=True)
class VerifiedIdentity:
    subject: str
    email: str
    email_verified: bool
    given_name: str | None = None
    family_name: str | None = None


class GoogleIdTokenVerifier:
    def __init__(self, client_id: str | None = None, request=None):
        self._client_id = client_id if client_id is not None else os.getenv("GOOGLE_CLIENT_ID", "")
        self._request = request

    def __call__(self, raw_token: str) -> VerifiedIdentity:
        if not self._client_id:
            raise SocialLoginNotConfiguredError("GOOGLE")
        from google.auth.transport import requests as google_requests
        from google.oauth2 import id_token

        if self._request is None:
            self._request = google_requests.Request()
        try:
            claims = id_token.verify_oauth2_token(raw_token, self._request, self._client_id)
        except ValueError as exc:
            raise InvalidCredentialsError() from exc
        if not claims.get("sub") or not claims.get("email"):
            raise InvalidCredentialsError()
        return VerifiedIdentity(
            subject=claims["sub"],
            email=claims["email"].strip().lower(),
            email_verified=bool(claims.get("email_verified")),
            given_name=claims.get("given_name"),
            family_name=claims.get("family_name"),
        )
