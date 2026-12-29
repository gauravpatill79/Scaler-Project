"""Every event this service publishes conforms to its contract fixture."""
from __future__ import annotations

import json

from app.domain.enums import AuthProviderType
from app.infrastructure.security.google_verifier import VerifiedIdentity
from tests.contracts import assert_conforms, topics_published_by


def test_every_published_event_matches_its_contract(ctx):
    ctx.user_service.register("ana@example.com", "correct-horse")
    pair = ctx.auth.login(AuthProviderType.EMAIL_PASSWORD, {"email": "ana@example.com", "password": "correct-horse"})
    assert pair.access_token
    user = ctx.users.find_by_email("ana@example.com")
    ctx.user_service.update_profile(user.id, city="Pune")
    raw = ctx.reset.request_reset("ana@example.com")
    ctx.reset.confirm_reset(raw, "new-password-1")
    ctx.verified_social["g"] = VerifiedIdentity("g-1", "bo@gmail.com", True, "Bo", None)
    ctx.auth.login(AuthProviderType.GOOGLE, {"id_token": "g"})

    seen = set()
    for topic, event in ctx.publisher.published:
        assert_conforms(json.loads(event.to_json()), topic)
        seen.add(topic)
    assert seen == topics_published_by("user_management_service")
