import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from test_mvp import auth, bootstrap_org, make_client

from app.services.query_safety import execute_subset


def subset():
    connection = sqlite3.connect(":memory:")
    connection.execute("CREATE TABLE log_events(id INTEGER, message TEXT)")
    connection.executemany(
        "INSERT INTO log_events VALUES (?,?)", [(1, "delete this reminder"), (2, "keep")]
    )
    return connection


def test_sql_keywords_in_string_literals_are_valid():
    conn = subset()
    columns, rows = execute_subset(
        conn, "log_events", "SELECT message FROM log_events WHERE message LIKE '%delete%'", 20, 1000
    )
    assert columns == ["message"] and rows == [["delete this reminder"]]
    with pytest.raises(sqlite3.ProgrammingError):
        conn.execute("SELECT 1")


@pytest.mark.parametrize(
    "query",
    [
        "DELETE FROM log_events",
        "SELECT * FROM sqlite_master",
        'SELECT load_extension("untrusted")',
        "SELECT randomblob(999999999)",
        "SELECT * FROM log_events; DELETE FROM log_events",
        "SELECT nonexistent FROM log_events",
        "SELECT CAST(message AS BLOB) FROM log_events",
        "SELECT 1e999",
    ],
)
def test_unsupported_sql_is_controlled_error_and_connection_closes(query):
    conn = subset()
    with pytest.raises(HTTPException) as exc:
        execute_subset(conn, "log_events", query, 20, 1000)
    assert exc.value.status_code == 400
    with pytest.raises(sqlite3.ProgrammingError):
        conn.execute("SELECT 1")


def test_cross_join_query_is_interrupted():
    conn = subset()
    conn.executemany("INSERT INTO log_events VALUES (?,?)", [(i, "row") for i in range(3, 100)])
    with pytest.raises(HTTPException) as exc:
        execute_subset(
            conn,
            "log_events",
            "SELECT count(*) FROM log_events a, log_events b, log_events c, log_events d, log_events e",
            10,
            10,
        )
    assert exc.value.status_code == 408


@pytest.fixture
def workspace(tmp_path):
    with make_client(tmp_path) as client:
        plain = bootstrap_org(client, "acme", "admin@acme.example.com")
        yield client, auth(plain)


def window():
    now = datetime.now(timezone.utc)
    return {
        "start_time": (now - timedelta(hours=1)).isoformat(),
        "end_time": (now + timedelta(hours=1)).isoformat(),
    }


def test_search_filters_before_result_limit(workspace):
    client, headers = workspace
    now = datetime.now(timezone.utc)
    rows = [
        {
            "timestamp": (now + timedelta(seconds=i)).isoformat(),
            "message": "MATCH" if i == 0 else "ignore",
        }
        for i in range(3)
    ]
    assert (
        client.post(
            "/api/v1/ingest/logs/json",
            headers=headers,
            json={"stream": "logs-default", "events": rows},
        ).status_code
        == 200
    )
    response = client.post(
        "/api/v1/logs/search", headers=headers, json={**window(), "text": "MATCH", "limit": 1}
    )
    assert response.status_code == 200 and [
        row["message"] for row in response.json()["results"]
    ] == ["MATCH"]


def test_trace_limit_does_not_truncate_its_span_count(workspace):
    client, headers = workspace
    now = datetime.now(timezone.utc).isoformat()
    spans = [
        {
            "trace_id": "trace",
            "span_id": str(i),
            "parent_span_id": None if i == 0 else "0",
            "service_name": "api",
            "operation_name": "request",
            "start_ts": now,
            "end_ts": now,
        }
        for i in range(3)
    ]
    assert (
        client.post(
            "/api/v1/ingest/traces",
            headers=headers,
            json={"stream": "traces-default", "spans": spans},
        ).status_code
        == 200
    )
    result = client.post("/api/v1/traces/search", headers=headers, json={**window(), "limit": 1})
    assert result.status_code == 200 and result.json()["results"][0]["span_count"] == 3


def test_trace_correlation_does_not_use_reused_span_id(workspace):
    client, headers = workspace
    now = datetime.now(timezone.utc).isoformat()
    span = {
        "trace_id": "one",
        "span_id": "root",
        "service_name": "api",
        "operation_name": "request",
        "start_ts": now,
        "end_ts": now,
    }
    assert (
        client.post(
            "/api/v1/ingest/traces",
            headers=headers,
            json={"stream": "traces-default", "spans": [span]},
        ).status_code
        == 200
    )
    rows = [
        {"timestamp": now, "message": trace, "trace_id": trace, "span_id": "root"}
        for trace in ["one", "two"]
    ]
    assert (
        client.post(
            "/api/v1/ingest/logs/json",
            headers=headers,
            json={"stream": "logs-default", "events": rows},
        ).status_code
        == 200
    )
    result = client.get("/api/v1/traces/one", headers=headers)
    assert result.status_code == 200 and [
        row["message"] for row in result.json()["correlated_logs"]
    ] == ["one"]
    token = client.post(
        "/api/v1/tokens",
        headers=headers,
        json={
            "name": "Trace reader",
            "token_type": "service",
            "role": "service_account",
            "scopes": ["traces:read"],
        },
    ).json()["plain_token"]
    restricted = client.get("/api/v1/traces/one", headers=auth(token)).json()
    assert restricted["correlated_logs"] == [] and restricted["correlated_logs_authorized"] is False


def test_metrics_group_mixed_label_types_without_crashing(workspace):
    client, headers = workspace
    now = datetime.now(timezone.utc).isoformat()
    points = [
        {"timestamp": now, "metric_name": "cpu", "value": 1, "labels": {"group": label}}
        for label in ["one", None, True, 1]
    ]
    assert (
        client.post(
            "/api/v1/ingest/metrics",
            headers=headers,
            json={"stream": "metrics-default", "points": points},
        ).status_code
        == 200
    )
    response = client.post(
        "/api/v1/metrics/query",
        headers=headers,
        json={**window(), "metric_name": "cpu", "group_by": ["group"]},
    )
    assert response.status_code == 200 and len(response.json()["series"]) == 4


@pytest.mark.parametrize(
    "query", ["avg(cpu{broken})", 'avg(cpu{x="one",x="two"})', "avg(cpu{x=bare})"]
)
def test_malformed_promql_is_client_error(workspace, query):
    client, headers = workspace
    response = client.post(
        "/api/v1/metrics/promql", headers=headers, json={**window(), "query": query}
    )
    assert response.status_code == 400, response.text
