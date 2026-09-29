from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError
from sqlalchemy import select
from test_mvp import auth, bootstrap_org, make_client

from app.models import ApiToken, Membership, User
from app.schemas import AlertRequest, PipelineRequest, SearchRequest, TokenCreateRequest
from app.security import hash_password, hash_token, verify_password


@pytest.mark.parametrize(
    "bad",
    [
        "bad",
        "",
        "other$310000$salt$" + "a" * 64,
        "pbkdf2_sha256$999999999$salt$" + "a" * 64,
        "pbkdf2_sha256$abc$salt$abc",
    ],
)
def test_malformed_password_hash_is_rejected(bad):
    assert not verify_password("secret", bad)


def test_original_password_hash_still_works():
    stored = hash_password("password123")
    assert verify_password("password123", stored)
    assert not verify_password("wrong", stored)


@pytest.mark.parametrize(
    "changes",
    [
        {"limit": -1},
        {"limit": True},
        {"limit": 1001},
        {"typo": "hidden"},
        {"start_time": "2026-01-01T00:00:00"},
        {"end_time": "2025-01-01T00:00:00Z"},
        {"end_time": "2027-01-01T00:00:00Z"},
    ],
)
def test_search_rejects_invalid_bounds(changes):
    with pytest.raises(ValidationError):
        SearchRequest.model_validate(
            {"start_time": "2026-01-01T00:00:00Z", "end_time": "2026-01-02T00:00:00Z", **changes}
        )


def test_search_normalizes_offset_before_sqlite():
    request = SearchRequest(
        start_time="2026-01-01T04:00:00+04:00", end_time="2026-01-01T05:00:00+04:00"
    )
    assert request.start_time == datetime(2026, 1, 1, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    "definition",
    [
        {"steps": [{"type": "explode-world"}]},
        {"steps": []},
        {"steps": [{"type": "route_stream", "stream": "../../other"}]},
        {"steps": [{"type": "redact", "fields": "password"}]},
        {"steps": [{"type": "enrich", "fields": {}, "unknown": True}]},
    ],
)
def test_bad_pipeline_configuration_rejected(definition):
    with pytest.raises(ValidationError):
        PipelineRequest(name="Example", source_type="logs", definition=definition)


def test_metric_pipeline_cannot_use_log_transform():
    with pytest.raises(ValidationError):
        PipelineRequest(
            name="Example",
            source_type="metrics",
            definition={
                "steps": [{"type": "logs_to_metric", "field": "elapsed", "metric_name": "latency"}]
            },
        )


def test_bad_alert_query_rejected_on_creation():
    with pytest.raises(ValidationError):
        AlertRequest(name="Broken", module="metrics", condition={"threshold": 90})


def test_ingest_token_cannot_include_admin_role():
    with pytest.raises(ValidationError):
        TokenCreateRequest(
            name="Collector", token_type="ingest", role="org_admin", scopes=["logs:write"]
        )


def test_validation_response_does_not_echo_password(tmp_path):
    with make_client(tmp_path) as client:
        response = client.post(
            "/api/v1/auth/login",
            json={
                "email": "bad",
                "org_slug": "acme",
                "password": "VERYPRIVATE",
                "unknown": "ALSO_PRIVATE",
            },
        )
        assert response.status_code == 422
        assert "VERYPRIVATE" not in response.text and "ALSO_PRIVATE" not in response.text


@pytest.mark.parametrize("change", ["expired", "inactive", "demoted", "membership-removed"])
def test_token_rechecked_against_current_access(tmp_path, change):
    with make_client(tmp_path) as client:
        plain = bootstrap_org(client, "acme", "admin@acme.example.com")
        with client.app.state.SessionLocal() as db:
            token = db.scalar(select(ApiToken).where(ApiToken.token_hash == hash_token(plain)))
            assert token.expires_at.tzinfo is not None
            if change == "expired":
                token.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
            if change == "inactive":
                db.get(User, token.user_id).is_active = False
            membership = db.scalar(select(Membership).where(Membership.user_id == token.user_id))
            if change == "demoted":
                membership.role = "viewer"
            if change == "membership-removed":
                db.delete(membership)
            db.commit()
        assert client.get("/api/v1/auth/me", headers=auth(plain)).status_code == 401


def test_login_case_insensitive_and_disabled_user_denied(tmp_path):
    with make_client(tmp_path) as client:
        bootstrap_org(client, "acme", "Admin@acme.example.com")
        credentials = {
            "email": "ADMIN@acme.example.com",
            "password": "password123",
            "org_slug": "acme",
        }
        assert client.post("/api/v1/auth/login", json=credentials).status_code == 200
        with client.app.state.SessionLocal() as db:
            db.scalar(select(User)).is_active = False
            db.commit()
        assert client.post("/api/v1/auth/login", json=credentials).status_code == 401


def test_scoped_service_cannot_mint_admin_or_user_token(tmp_path):
    with make_client(tmp_path) as client:
        admin = bootstrap_org(client, "acme", "admin@acme.example.com")
        service = client.post(
            "/api/v1/tokens",
            headers=auth(admin),
            json={
                "name": "Provisioning",
                "token_type": "service",
                "role": "service_account",
                "scopes": ["iam:write"],
            },
        )
        assert service.status_code == 200, service.text
        headers = auth(service.json()["plain_token"])
        for kind, role in [("service", "org_admin"), ("user", "service_account")]:
            response = client.post(
                "/api/v1/tokens",
                headers=headers,
                json={"name": "Escalate", "token_type": kind, "role": role},
            )
            assert response.status_code == 403, response.text
        response = client.post(
            "/api/v1/orgs/users",
            headers=headers,
            json={
                "email": "new@acme.example.com",
                "password": "password123",
                "display_name": "New",
                "role": "org_admin",
            },
        )
        assert response.status_code == 403


def test_duplicate_email_is_conflict_and_transaction_rolls_back(tmp_path):
    with make_client(tmp_path) as client:
        admin = bootstrap_org(client, "acme", "admin@acme.example.com")
        payload = {
            "email": "ADMIN@acme.example.com",
            "password": "password123",
            "display_name": "Duplicate",
            "role": "viewer",
        }
        response = client.post("/api/v1/orgs/users", headers=auth(admin), json=payload)
        assert response.status_code == 409, response.text
        assert "password123" not in response.text and "INSERT" not in response.text
        assert len(client.get("/api/v1/orgs/users", headers=auth(admin)).json()) == 1
