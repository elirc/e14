from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select
from test_mvp import auth, bootstrap_org, create_org, make_client

from app.models import AuditLog


def payloads():
    now = datetime.now(timezone.utc)
    return [
        ("streams", {"name": "custom-logs", "type": "logs", "retention_days": 30}),
        (
            "dashboards",
            {
                "name": "Operations",
                "description": "Review service health",
                "panels": [
                    {"title": "Recent logs", "panel_type": "table", "query": {"module": "logs"}}
                ],
            },
        ),
        (
            "alerts",
            {
                "name": "Log count",
                "module": "logs",
                "condition": {
                    "start_time": (now - timedelta(minutes=10)).isoformat(),
                    "end_time": now.isoformat(),
                    "threshold": 2,
                },
            },
        ),
        (
            "pipelines",
            {
                "name": "Environment",
                "source_type": "logs",
                "definition": {"steps": [{"type": "enrich", "fields": {"env": "local"}}]},
            },
        ),
        (
            "saved-queries",
            {
                "name": "Recent logs",
                "module": "logs",
                "query_text": "SELECT message FROM log_events",
                "params": {},
            },
        ),
    ]


@pytest.fixture
def workspace(tmp_path):
    with make_client(tmp_path) as client:
        plain = bootstrap_org(client, "acme", "admin@acme.example.com")
        yield client, auth(plain)


@pytest.mark.parametrize("resource,payload", payloads())
def test_full_crud_requires_current_revision_and_audits(workspace, resource, payload):
    client, headers = workspace
    path = "/api/v1/" + resource
    created = client.post(path, headers=headers, json=payload)
    assert created.status_code == 200, created.text
    record = created.json()
    assert record["version"] == 1 and created.headers["etag"] == '"v1"'
    detail = path + "/" + str(record["id"])
    assert client.get(detail, headers=headers).json() == record
    edited = {**payload, "name": "Edited"}
    assert client.put(detail, headers=headers, json=edited).status_code == 428
    assert client.put(detail, headers={**headers, "If-Match": "*"}, json=edited).status_code == 400
    updated = client.put(detail, headers={**headers, "If-Match": '"v1"'}, json=edited)
    assert updated.status_code == 200, updated.text
    assert updated.json()["version"] == 2 and updated.headers["etag"] == '"v2"'
    assert (
        client.put(detail, headers={**headers, "If-Match": '"v1"'}, json=payload).status_code == 409
    )
    assert client.delete(detail, headers={**headers, "If-Match": '"v1"'}).status_code == 409
    assert client.get(detail, headers=headers).json()["name"] == "Edited"
    assert client.delete(detail, headers={**headers, "If-Match": '"v2"'}).json() == {
        "deleted": True
    }
    assert client.get(detail, headers=headers).status_code == 404
    with client.app.state.SessionLocal() as db:
        actions = db.scalars(
            select(AuditLog.action).where(AuditLog.resource_type == resource)
        ).all()
        assert actions == [resource + ".create", resource + ".update", resource + ".delete"]


def test_cross_tenant_records_are_not_exposed(workspace):
    client, headers = workspace
    beta = auth(
        create_org(client, headers["Authorization"].split()[1], "beta", "admin@beta.example.com")
    )
    for resource, payload in payloads():
        path = "/api/v1/" + resource
        record = client.post(path, headers=headers, json=payload).json()
        detail = path + "/" + str(record["id"])
        assert client.get(detail, headers=beta).status_code == 404
        assert (
            client.put(detail, headers={**beta, "If-Match": '"v1"'}, json=payload).status_code
            == 404
        )
        assert client.delete(detail, headers={**beta, "If-Match": '"v1"'}).status_code == 404


def test_stable_pagination_and_duplicate_conflict(workspace):
    client, headers = workspace
    path = "/api/v1/dashboards"
    for name in ("one", "two", "three"):
        assert client.post(path, headers=headers, json={"name": name}).status_code == 200
    first = client.get(path + "?limit=2", headers=headers)
    second = client.get(path + "?limit=2&offset=2", headers=headers)
    assert first.headers["x-total-count"] == "3"
    assert [item["name"] for item in first.json() + second.json()] == ["one", "two", "three"]
    assert client.get(path + "?limit=101", headers=headers).status_code == 422
    assert client.post(path, headers=headers, json={"name": "one"}).status_code == 409


def scoped_token(client, headers, scopes):
    result = client.post(
        "/api/v1/tokens",
        headers=headers,
        json={
            "name": "Scoped",
            "token_type": "service",
            "role": "service_account",
            "scopes": scopes,
        },
    )
    assert result.status_code == 200, result.text
    return auth(result.json()["plain_token"])


def test_saved_queries_are_module_scoped_and_read_does_not_grant_write(workspace):
    client, headers = workspace
    logs = scoped_token(client, headers, ["logs:read"])
    metrics = scoped_token(client, headers, ["metrics:read", "metrics:write"])
    path = "/api/v1/saved-queries"
    payload = {"module": "metrics", "name": "CPU", "query_text": "SELECT value FROM metric_points"}
    created = client.post(path, headers=metrics, json=payload)
    assert created.status_code == 200, created.text
    detail = path + "/" + str(created.json()["id"])
    assert client.get(path, headers=logs).json() == []
    assert client.get(detail, headers=logs).status_code == 403
    assert client.post(path, headers=logs, json={**payload, "module": "logs"}).status_code == 403
    assert (
        client.put(
            detail, headers={**metrics, "If-Match": '"v1"'}, json={**payload, "module": "logs"}
        ).status_code
        == 403
    )


def test_stream_reference_guard_and_default_stream_protection(workspace):
    client, headers = workspace
    path = "/api/v1/streams"
    streams = client.get(path, headers=headers).json()
    default = next(row for row in streams if row["name"] == "logs-default")
    assert (
        client.delete(
            path + "/" + str(default["id"]), headers={**headers, "If-Match": '"v1"'}
        ).status_code
        == 409
    )
    custom = client.post(path, headers=headers, json={"name": "routed", "type": "logs"}).json()
    pipeline = client.post(
        "/api/v1/pipelines",
        headers=headers,
        json={
            "name": "Route",
            "source_type": "logs",
            "definition": {"steps": [{"type": "route_stream", "stream": "routed"}]},
        },
    )
    assert pipeline.status_code == 200
    assert (
        client.delete(
            path + "/" + str(custom["id"]), headers={**headers, "If-Match": '"v1"'}
        ).status_code
        == 409
    )


def test_panel_only_change_advances_dashboard_revision(workspace):
    client, headers = workspace
    record = client.post("/api/v1/dashboards", headers=headers, json={"name": "Ops"}).json()
    path = "/api/v1/dashboards/" + str(record["id"])
    changed = client.put(
        path,
        headers={**headers, "If-Match": '"v1"'},
        json={"name": "Ops", "panels": [{"title": "CPU", "panel_type": "line"}]},
    )
    assert changed.status_code == 200 and changed.json()["version"] == 2
    assert changed.json()["panels"][0]["title"] == "CPU"
