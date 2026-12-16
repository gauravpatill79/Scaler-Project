"""PRD 1.1 / audit item 9: registration and sign-in with Google."""
from __future__ import annotations

import pytest

from app.domain.enums import AuthProviderType
from app.domain.exceptions import (
    InvalidCredentialsError,
    SocialEmailNotVerifiedError,
    SocialLoginNotConfiguredError,
)
from app.infrastructure.security import google_verifier
from app.infrastructure.security.google_verifier import GoogleIdTokenVerifier, VerifiedIdentity


def _google(ctx, token="tok", subject="g-1", email="ana@gmail.com", verified=True):
    ctx.verified_social[token] = VerifiedIdentity(subject, email, verified, "Ana", "Lee")
    return ctx.auth.login(AuthProviderType.GOOGLE, {"id_token": token})


def test_first_sign_in_registers_with_profile_and_welcome_event(ctx):
    pair = _google(ctx)

    user = ctx.users.find_by_email("ana@gmail.com")
    assert ctx.tokens.decode(pair.access_token)["sub"] == user.id
    assert ctx.profiles.find_by_user_id(user.id).first_name == "Ana"
    registered = [e for t, e in ctx.publisher.published if t == "user.registered"]
    assert [(e.user_id, e.payload["email"]) for e in registered] == [(user.id, "ana@gmail.com")]


def test_second_sign_in_uses_the_link_and_does_not_re_register(ctx):
    _google(ctx)
    _google(ctx, email="changed@gmail.com")

    assert len(ctx.users._users) == 1
    assert [t for t, _ in ctx.publisher.published].count("user.registered") == 1


def test_links_to_an_existing_email_account_when_verified(ctx):
    existing = ctx.user_service.register("ana@gmail.com", "password-1")

    pair = _google(ctx)

    assert ctx.tokens.decode(pair.access_token)["sub"] == existing.id
    assert ctx.social.accounts[0].user_id == existing.id


def test_unverified_email_is_refused(ctx):
    ctx.user_service.register("ana@gmail.com", "password-1")
    with pytest.raises(SocialEmailNotVerifiedError):
        _google(ctx, verified=False)
    assert ctx.social.accounts == []


def test_missing_or_invalid_token_is_401(ctx):
    with pytest.raises(InvalidCredentialsError):
        ctx.auth.login(AuthProviderType.GOOGLE, {})
    with pytest.raises(InvalidCredentialsError):
        ctx.auth.login(AuthProviderType.GOOGLE, {"id_token": "forged"})


def test_facebook_is_not_offered(ctx):
    with pytest.raises(InvalidCredentialsError):
        ctx.auth.login(AuthProviderType.FACEBOOK, {"id_token": "tok"})


def test_verifier_requires_configuration():
    with pytest.raises(SocialLoginNotConfiguredError):
        GoogleIdTokenVerifier(client_id="")("token")


def test_verifier_checks_audience_and_maps_claims(monkeypatch):
    seen = {}

    def fake_verify(token, request, audience):
        seen.update(token=token, audience=audience)
        return {"sub": "g-9", "email": "Ana@Gmail.com", "email_verified": True, "given_name": "Ana"}

    monkeypatch.setattr("google.oauth2.id_token.verify_oauth2_token", fake_verify)
    identity = GoogleIdTokenVerifier(client_id="my-client.apps.googleusercontent.com", request=object())("raw")

    assert seen == {"token": "raw", "audience": "my-client.apps.googleusercontent.com"}
    assert identity == google_verifier.VerifiedIdentity("g-9", "ana@gmail.com", True, "Ana", None)


def test_verifier_maps_invalid_tokens_to_401(monkeypatch):
    def reject(token, request, audience):
        raise ValueError("Token has wrong audience")

    monkeypatch.setattr("google.oauth2.id_token.verify_oauth2_token", reject)
    with pytest.raises(InvalidCredentialsError):
        GoogleIdTokenVerifier(client_id="x", request=object())("raw")
