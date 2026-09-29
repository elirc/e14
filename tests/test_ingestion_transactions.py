from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier

import pytest
from sqlalchemy import func, select
from test_mvp import auth, bootstrap_org, create_org, make_client

from app.models import LogEvent, MetricPoint, Pipeline, PipelineRun, Stream, TraceSpan


@pytest.fixture
def workspace(tmp_path):
    with make_client(tmp_path) as client:
        token = bootstrap_org(client, "acme", "admin@acme.example.com")
        yield client, auth(token)


def log(value=12, key="request-1"):
    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "message": "Measured request",
        "dedupe_key": key,
        "attributes": {"elapsed": value},
    }


def pipeline(client, headers, name="Measured", steps=None):
    response = client.post(
        "/api/v1/pipelines",
        headers=headers,
        json={
            "name": name,
            "source_type": "logs",
            "definition": {
                "steps": steps
                or [{"type": "logs_to_metric", "metric_name": "latency", "field": "elapsed"}]
            },
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["id"]


def count(client, model):
    with client.app.state.SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(model))


def test_duplicate_batch_and_retry_emit_derived_metric_once(workspace):
    client, headers = workspace
    pipeline(client, headers)
    item = log()
    first = client.post(
        "/api/v1/ingest/logs/json",
        headers=headers,
        json={"stream": "logs-default", "events": [item, item]},
    )
    assert first.status_code == 200, first.text
    assert first.json() == {"accepted": 1, "skipped": 1, "derived_metrics": 1}
    second = client.post(
        "/api/v1/ingest/logs/json",
        headers=headers,
        json={"stream": "logs-default", "events": [item]},
    )
    assert second.json() == {"accepted": 0, "skipped": 1, "derived_metrics": 0}
    assert count(client, LogEvent) == count(client, MetricPoint) == 1


def test_failed_batch_transform_discards_partial_derived_metrics(workspace):
    client, headers = workspace
    pipeline(client, headers)
    response = client.post(
        "/api/v1/ingest/logs/json",
        headers=headers,
        json={
            "stream": "logs-default",
            "events": [log(12, "one"), log("PRIVATE_INVALID_VALUE", "two")],
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["accepted"] == 2 and response.json()["derived_metrics"] == 0
    assert count(client, MetricPoint) == 0
    with client.app.state.SessionLocal() as db:
        run = db.scalar(select(PipelineRun))
        assert run.status == "failed"
        assert "PRIVATE_INVALID_VALUE" not in run.error_message


def test_invalid_route_fails_open_without_partial_derived_metric(workspace):
    client, headers = workspace
    pipeline_id = pipeline(client, headers)
    # Simulate a legacy row whose route was never validated at creation.
    with client.app.state.SessionLocal() as db:
        db.get(Pipeline, pipeline_id).definition = {
            "steps": [
                {"type": "logs_to_metric", "metric_name": "latency", "field": "elapsed"},
                {"type": "route_stream", "stream": "missing-stream"},
            ]
        }
        db.commit()
    response = client.post(
        "/api/v1/ingest/logs/json",
        headers=headers,
        json={"stream": "logs-default", "events": [log()]},
    )
    assert response.status_code == 200 and response.json()["accepted"] == 1
    assert count(client, MetricPoint) == 0
    with client.app.state.SessionLocal() as db:
        assert db.scalar(select(PipelineRun)).status == "failed"


def test_pipeline_history_rolls_back_if_retention_fails(workspace, monkeypatch):
    client, headers = workspace
    pipeline(client, headers)

    def fail(*_args):
        raise RuntimeError("Injected transaction failure")

    monkeypatch.setattr("app.services.ingestion.maybe_enforce_retention", fail)
    with pytest.raises(RuntimeError, match="Injected"):
        client.post(
            "/api/v1/ingest/logs/json",
            headers=headers,
            json={"stream": "logs-default", "events": [log()]},
        )
    assert count(client, LogEvent) == count(client, MetricPoint) == count(client, PipelineRun) == 0


def test_manual_run_uses_only_selected_pipeline(workspace):
    client, headers = workspace
    selected = pipeline(
        client, headers, "First", [{"type": "enrich", "fields": {"selected": True}}]
    )
    pipeline(client, headers, "Second", [{"type": "enrich", "fields": {"unselected": True}}])
    response = client.post(f"/api/v1/pipelines/{selected}/run", headers=headers, json=[log()])
    assert response.status_code == 200, response.text
    assert response.json()["processed"][0]["attributes"] == {"elapsed": 12, "selected": True}
    assert count(client, PipelineRun) == 1 and count(client, LogEvent) == 0


def test_concurrent_duplicate_ingest_is_idempotent(workspace):
    client, headers = workspace
    pipeline(client, headers)
    barrier = Barrier(2)

    def post():
        barrier.wait(timeout=10)
        return client.post(
            "/api/v1/ingest/logs/json",
            headers=headers,
            json={"stream": "logs-default", "events": [log()]},
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.submit(post), pool.submit(post)
        responses = [a.result(timeout=30), b.result(timeout=30)]
    assert [r.status_code for r in responses] == [200, 200]
    assert sorted(r.json()["accepted"] for r in responses) == [0, 1]
    assert count(client, LogEvent) == count(client, MetricPoint) == 1


def test_ingesting_one_org_does_not_delete_other_org_history(workspace):
    client, headers = workspace
    create_org(client, headers["Authorization"].split()[1], "beta", "admin@beta.example.com")
    with client.app.state.SessionLocal() as db:
        beta_stream = db.scalar(
            select(Stream).where(Stream.name == "logs-default", Stream.organization_id != 1)
        )
        db.add(
            LogEvent(
                organization_id=beta_stream.organization_id,
                stream_id=beta_stream.id,
                event_ts=datetime.now(timezone.utc) - timedelta(days=90),
                message="Old Beta event",
            )
        )
        db.commit()
    response = client.post(
        "/api/v1/ingest/logs/json",
        headers=headers,
        json={"stream": "logs-default", "events": [log()]},
    )
    assert response.status_code == 200
    assert count(client, LogEvent) == 2


def span(identifier, parent=None):
    now = datetime.now(timezone.utc).isoformat()
    return {
        "trace_id": "trace-1",
        "span_id": identifier,
        "parent_span_id": parent,
        "service_name": "api",
        "operation_name": "Example",
        "start_ts": now,
        "end_ts": now,
    }


def test_trace_duplicates_in_batch_are_skipped(workspace):
    client, headers = workspace
    item = span("root")
    response = client.post(
        "/api/v1/ingest/traces",
        headers=headers,
        json={"stream": "traces-default", "spans": [item, item]},
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"accepted": 1, "skipped": 1}


def test_trace_cycle_rejected_across_separate_batches(workspace):
    client, headers = workspace
    first = client.post(
        "/api/v1/ingest/traces",
        headers=headers,
        json={"stream": "traces-default", "spans": [span("one", "two")]},
    )
    assert first.status_code == 200
    second = client.post(
        "/api/v1/ingest/traces",
        headers=headers,
        json={"stream": "traces-default", "spans": [span("two", "one")]},
    )
    assert second.status_code == 422, second.text
    assert count(client, TraceSpan) == 1


def test_metric_duplicates_in_batch_are_skipped(workspace):
    client, headers = workspace
    item = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "metric_name": "cpu",
        "value": 12,
        "dedupe_key": "measurement-1",
    }
    response = client.post(
        "/api/v1/ingest/metrics",
        headers=headers,
        json={"stream": "metrics-default", "points": [item, item]},
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"accepted": 1, "skipped": 1}
