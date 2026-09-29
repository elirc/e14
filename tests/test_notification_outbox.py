import socket
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select
from test_mvp import auth, bootstrap_org, make_client

from app.models import AlertDelivery
from app.services.notification_outbox import deliver_one, send_https


@pytest.fixture
def workspace(tmp_path):
    with make_client(tmp_path) as client:
        token = bootstrap_org(client, "acme", "admin@acme.example.com")
        yield client, auth(token)


def alert(client, headers, *, enabled=True, notifications=None):
    now = datetime.now(timezone.utc)
    response = client.post(
        "/api/v1/alerts",
        headers=headers,
        json={
            "name": "Example",
            "module": "logs",
            "enabled": enabled,
            "condition": {
                "start_time": (now - timedelta(hours=1)).isoformat(),
                "end_time": (now + timedelta(hours=1)).isoformat(),
                "threshold": 0,
            },
            "notifications": notifications
            or [{"type": "webhook", "target": "https://hooks.example.com/inbox"}],
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["id"]


def test_default_alert_simulates_without_network(workspace, monkeypatch):
    client, headers = workspace

    def forbidden(*_args, **_kwargs):
        raise AssertionError("Network must not be used")

    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    identifier = alert(client, headers)
    first = client.post(f"/api/v1/alerts/{identifier}/test", headers=headers)
    assert first.status_code == 200 and first.json()["deliveries"][0]["status"] == "simulated"
    assert (
        client.post(f"/api/v1/alerts/{identifier}/test", headers=headers).json()["deduped"] is True
    )


def test_alert_evaluation_requires_module_read_permission(workspace):
    client, headers = workspace
    identifier = alert(client, headers)
    token = client.post(
        "/api/v1/tokens",
        headers=headers,
        json={
            "name": "Alert metadata only",
            "token_type": "service",
            "role": "service_account",
            "scopes": ["alerts:write"],
        },
    ).json()["plain_token"]
    assert client.post(f"/api/v1/alerts/{identifier}/test", headers=auth(token)).status_code == 403


def test_disabled_alert_requires_explicit_enable(workspace):
    client, headers = workspace
    identifier = alert(client, headers, enabled=False)
    assert client.post(f"/api/v1/alerts/{identifier}/test", headers=headers).status_code == 409


def queue(client, headers):
    cfg = client.app.state.settings
    cfg.allow_notifications = True
    cfg.webhook_hosts = ("hooks.example.com",)
    identifier = alert(client, headers)
    response = client.post(f"/api/v1/alerts/{identifier}/test", headers=headers)
    assert response.status_code == 200 and response.json()["deliveries"][0]["status"] == "pending"
    with client.app.state.SessionLocal() as db:
        delivery_id = db.scalar(select(AlertDelivery.id))
    return identifier, delivery_id


def test_queued_delivery_is_durable_and_claimed_once(workspace):
    client, headers = workspace
    identifier, delivery_id = queue(client, headers)
    calls = []

    def fake_sender(url, payload, cfg):
        calls.append((url, payload))

    assert (
        deliver_one(
            client.app.state.SessionLocal,
            client.app.state.settings,
            delivery_id,
            sender=fake_sender,
        )
        == "sent"
    )
    assert calls[0][1]["delivery_id"] == delivery_id and len(calls) == 1
    with pytest.raises(ValueError, match="pending"):
        deliver_one(
            client.app.state.SessionLocal,
            client.app.state.settings,
            delivery_id,
            sender=fake_sender,
        )
    assert len(calls) == 1


def test_uncertain_delivery_is_not_automatically_retried_or_deleted(workspace):
    client, headers = workspace
    identifier, delivery_id = queue(client, headers)

    def ambiguous(*_args):
        raise TimeoutError("Receiver may have accepted it")

    assert (
        deliver_one(
            client.app.state.SessionLocal, client.app.state.settings, delivery_id, sender=ambiguous
        )
        == "uncertain"
    )
    latest = client.get(f"/api/v1/alerts/{identifier}", headers=headers).json()
    assert (
        client.delete(
            f"/api/v1/alerts/{identifier}",
            headers={**headers, "If-Match": f'"v{latest["version"]}"'},
        ).status_code
        == 409
    )
    with pytest.raises(ValueError, match="pending"):
        deliver_one(
            client.app.state.SessionLocal, client.app.state.settings, delivery_id, sender=ambiguous
        )


def test_delivery_requires_operator_opt_in(workspace):
    client, headers = workspace
    with pytest.raises(ValueError, match="OBS_ALLOW_NOTIFICATIONS"):
        deliver_one(
            client.app.state.SessionLocal, client.app.state.settings, 1, sender=lambda *_: None
        )


@pytest.mark.parametrize(
    "address", ["127.0.0.1", "10.0.0.1", "169.254.169.254", "::1", "192.168.1.1"]
)
def test_webhook_private_dns_is_rejected_before_connecting(workspace, monkeypatch, address):
    client, headers = workspace
    cfg = replace(
        client.app.state.settings, webhook_hosts=("hooks.example.com",), allow_notifications=True
    )
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *_args, **_kwargs: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 443))],
    )
    monkeypatch.setattr(
        socket,
        "create_connection",
        lambda *_args, **_kwargs: pytest.fail("Must not connect to a private address"),
    )
    with pytest.raises(ValueError, match="public IP"):
        send_https("https://hooks.example.com/inbox", {}, cfg)


def test_log_alert_counts_matches_before_display_limit(workspace):
    client, headers = workspace
    now = datetime.now(timezone.utc)
    rows = [{"timestamp": now.isoformat(), "message": str(i)} for i in range(3)]
    assert (
        client.post(
            "/api/v1/ingest/logs/json",
            headers=headers,
            json={"stream": "logs-default", "events": rows},
        ).status_code
        == 200
    )
    created = client.post(
        "/api/v1/alerts",
        headers=headers,
        json={
            "name": "Count",
            "module": "logs",
            "condition": {
                "start_time": (now - timedelta(hours=1)).isoformat(),
                "end_time": (now + timedelta(hours=1)).isoformat(),
                "threshold": 2,
                "operator": "gt",
                "limit": 1,
            },
        },
    )
    assert created.status_code == 200
    result = client.post(f"/api/v1/alerts/{created.json()['id']}/test", headers=headers)
    assert (
        result.status_code == 200
        and result.json()["triggered"] is True
        and result.json()["evaluation"]["value"] == 3
    )
