from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.api import create_app
from app.config import Settings


def make_client(
    tmp_path, *, query_scan_limit: int = 50_000, query_row_limit: int = 1_000
) -> TestClient:
    settings = Settings(
        database_url=f"sqlite:///{(tmp_path / 'test.db').resolve()}",
        data_dir=tmp_path.resolve(),
        query_row_limit=query_row_limit,
        query_scan_limit=query_scan_limit,
        query_timeout_ms=5_000,
        ingest_max_payload_bytes=1_048_576,
        rate_limit_per_minute=600,
        testing=True,
    )
    app = create_app(settings)
    return TestClient(app)


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def bootstrap_org(client: TestClient, slug: str, email: str) -> str:
    response = client.post(
        "/api/v1/setup/bootstrap",
        json={
            "org_name": slug.upper(),
            "org_slug": slug,
            "email": email,
            "password": "password123",
            "display_name": f"{slug} admin",
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["token"]


def create_org(client: TestClient, admin_token: str, slug: str, email: str) -> str:
    response = client.post(
        "/api/v1/orgs",
        headers=auth(admin_token),
        json={
            "org_name": slug.upper(),
            "org_slug": slug,
            "admin_email": email,
            "admin_password": "password123",
            "admin_display_name": f"{slug} admin",
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["token"]


def iso(value: datetime) -> str:
    return value.isoformat()


def test_tenant_isolation(tmp_path):
    with make_client(tmp_path) as client:
        acme_token = bootstrap_org(client, "acme", "admin@acme.example.com")
        beta_token = create_org(client, acme_token, "beta", "admin@beta.example.com")
        now = datetime.now(timezone.utc)

        acme_ingest = client.post(
            "/api/v1/ingest/logs/json",
            headers=auth(acme_token),
            json={
                "stream": "logs-default",
                "events": [
                    {"timestamp": iso(now), "message": "acme-only", "attributes": {"env": "prod"}}
                ],
            },
        )
        beta_ingest = client.post(
            "/api/v1/ingest/logs/json",
            headers=auth(beta_token),
            json={
                "stream": "logs-default",
                "events": [
                    {"timestamp": iso(now), "message": "beta-only", "attributes": {"env": "dev"}}
                ],
            },
        )
        assert acme_ingest.status_code == 200, acme_ingest.text
        assert beta_ingest.status_code == 200, beta_ingest.text

        window = {
            "start_time": iso(now - timedelta(minutes=5)),
            "end_time": iso(now + timedelta(minutes=5)),
            "limit": 50,
        }
        acme_search = client.post("/api/v1/logs/search", headers=auth(acme_token), json=window)
        beta_search = client.post("/api/v1/logs/search", headers=auth(beta_token), json=window)
        assert acme_search.status_code == 200, acme_search.text
        assert beta_search.status_code == 200, beta_search.text

        acme_messages = [item["message"] for item in acme_search.json()["results"]]
        beta_messages = [item["message"] for item in beta_search.json()["results"]]
        assert acme_messages == ["acme-only"]
        assert beta_messages == ["beta-only"]


def test_ingestion_validation_and_query_limits(tmp_path):
    with make_client(tmp_path, query_scan_limit=2, query_row_limit=2) as client:
        token = bootstrap_org(client, "acme", "admin@acme.example.com")
        now = datetime.now(timezone.utc)

        bad_ingest = client.post(
            "/api/v1/ingest/logs/json", headers=auth(token), json={"events": []}
        )
        assert bad_ingest.status_code == 422

        for idx in range(3):
            ingest = client.post(
                "/api/v1/ingest/logs/json",
                headers=auth(token),
                json={
                    "stream": "logs-default",
                    "events": [
                        {
                            "timestamp": iso(now + timedelta(seconds=idx)),
                            "message": f"line-{idx}",
                            "attributes": {"idx": idx},
                        }
                    ],
                },
            )
            assert ingest.status_code == 200, ingest.text

        limited = client.post(
            "/api/v1/logs/search",
            headers=auth(token),
            json={
                "start_time": iso(now - timedelta(minutes=1)),
                "end_time": iso(now + timedelta(minutes=1)),
                "limit": 10,
            },
        )
        assert limited.status_code == 400
        assert "scan cap exceeded" in limited.text


def test_trace_log_correlation(tmp_path):
    with make_client(tmp_path) as client:
        token = bootstrap_org(client, "acme", "admin@acme.example.com")
        now = datetime.now(timezone.utc)

        trace_ingest = client.post(
            "/api/v1/ingest/traces",
            headers=auth(token),
            json={
                "stream": "traces-default",
                "spans": [
                    {
                        "trace_id": "trace-1",
                        "span_id": "root",
                        "service_name": "api",
                        "operation_name": "GET /checkout",
                        "status": "ok",
                        "start_ts": iso(now),
                        "end_ts": iso(now + timedelta(milliseconds=50)),
                        "attributes": {},
                    },
                    {
                        "trace_id": "trace-1",
                        "span_id": "db1",
                        "parent_span_id": "root",
                        "service_name": "db",
                        "operation_name": "SELECT orders",
                        "status": "ok",
                        "start_ts": iso(now + timedelta(milliseconds=5)),
                        "end_ts": iso(now + timedelta(milliseconds=30)),
                        "attributes": {},
                    },
                ],
            },
        )
        log_ingest = client.post(
            "/api/v1/ingest/logs/json",
            headers=auth(token),
            json={
                "stream": "logs-default",
                "events": [
                    {
                        "timestamp": iso(now + timedelta(milliseconds=10)),
                        "message": "query executed",
                        "service": "db",
                        "trace_id": "trace-1",
                        "span_id": "db1",
                        "attributes": {},
                    }
                ],
            },
        )
        assert trace_ingest.status_code == 200, trace_ingest.text
        assert log_ingest.status_code == 200, log_ingest.text

        detail = client.get("/api/v1/traces/trace-1", headers=auth(token))
        assert detail.status_code == 200, detail.text
        body = detail.json()
        assert body["correlated_logs"][0]["message"] == "query executed"
        assert {"source": "api", "target": "db"} in body["service_map"]


def test_alert_deduping(tmp_path):
    with make_client(tmp_path) as client:
        token = bootstrap_org(client, "acme", "admin@acme.example.com")
        now = datetime.now(timezone.utc)

        ingest = client.post(
            "/api/v1/ingest/metrics",
            headers=auth(token),
            json={
                "stream": "metrics-default",
                "points": [
                    {
                        "timestamp": iso(now),
                        "metric_name": "cpu_usage",
                        "value": 95,
                        "labels": {"service": "api"},
                    }
                ],
            },
        )
        assert ingest.status_code == 200, ingest.text

        alert = client.post(
            "/api/v1/alerts",
            headers=auth(token),
            json={
                "name": "cpu high",
                "module": "metrics",
                "condition": {
                    "start_time": iso(now - timedelta(minutes=1)),
                    "end_time": iso(now + timedelta(minutes=1)),
                    "metric_name": "cpu_usage",
                    "aggregate": "avg",
                    "threshold": 90,
                    "operator": "gte",
                    "filters": {"service": "api"},
                },
                "notifications": [{"type": "email", "target": "ops@example.com"}],
            },
        )
        assert alert.status_code == 200, alert.text
        alert_id = alert.json()["id"]

        first = client.post(f"/api/v1/alerts/{alert_id}/test", headers=auth(token))
        second = client.post(f"/api/v1/alerts/{alert_id}/test", headers=auth(token))
        assert first.status_code == 200, first.text
        assert second.status_code == 200, second.text
        assert first.json()["triggered"] is True
        assert first.json()["deduped"] is False
        assert second.json()["deduped"] is True


def test_pipeline_transform_safety(tmp_path):
    with make_client(tmp_path) as client:
        token = bootstrap_org(client, "acme", "admin@acme.example.com")
        pipeline = client.post(
            "/api/v1/pipelines",
            headers=auth(token),
            json={
                "name": "broken-log-pipeline",
                "source_type": "logs",
                "definition": {
                    "steps": [
                        {"type": "logs_to_metric", "metric_name": "latency", "field": "elapsed"}
                    ]
                },
                "enabled": True,
            },
        )
        assert pipeline.status_code == 200, pipeline.text
        pipeline_id = pipeline.json()["id"]
        now = datetime.now(timezone.utc)

        ingest = client.post(
            "/api/v1/ingest/logs/json",
            headers=auth(token),
            json={
                "stream": "logs-default",
                "events": [
                    {
                        "timestamp": iso(now),
                        "message": "still-ingested",
                        "attributes": {"safe": True, "elapsed": "not-a-number"},
                    }
                ],
            },
        )
        assert ingest.status_code == 200, ingest.text
        assert ingest.json()["accepted"] == 1

        search = client.post(
            "/api/v1/logs/search",
            headers=auth(token),
            json={
                "start_time": iso(now - timedelta(minutes=1)),
                "end_time": iso(now + timedelta(minutes=1)),
                "limit": 10,
            },
        )
        runs = client.get(f"/api/v1/pipelines/{pipeline_id}/runs", headers=auth(token))
        assert search.status_code == 200, search.text
        assert runs.status_code == 200, runs.text
        assert search.json()["results"][0]["message"] == "still-ingested"
        assert runs.json()[0]["status"] == "failed"
