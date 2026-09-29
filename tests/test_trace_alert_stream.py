from datetime import datetime, timedelta, timezone

from test_mvp import auth, bootstrap_org, make_client


def test_trace_alert_respects_selected_stream(tmp_path):
    with make_client(tmp_path) as client:
        headers = auth(bootstrap_org(client, "acme", "admin@acme.example.com"))
        stream = client.post(
            "/api/v1/streams", headers=headers, json={"name": "quiet-traces", "type": "traces"}
        )
        assert stream.status_code == 200
        now = datetime.now(timezone.utc)
        span = {
            "trace_id": "busy",
            "span_id": "root",
            "service_name": "api",
            "operation_name": "request",
            "start_ts": now.isoformat(),
            "end_ts": (now + timedelta(milliseconds=100)).isoformat(),
        }
        assert (
            client.post(
                "/api/v1/ingest/traces",
                headers=headers,
                json={"stream": "traces-default", "spans": [span]},
            ).status_code
            == 200
        )
        created = client.post(
            "/api/v1/alerts",
            headers=headers,
            json={
                "name": "Quiet stream",
                "module": "traces",
                "condition": {
                    "stream": "quiet-traces",
                    "start_time": (now - timedelta(hours=1)).isoformat(),
                    "end_time": (now + timedelta(hours=1)).isoformat(),
                    "threshold": 1,
                },
            },
        )
        assert created.status_code == 200, created.text
        evaluated = client.post(f"/api/v1/alerts/{created.json()['id']}/test", headers=headers)
        assert evaluated.status_code == 200, evaluated.text
        assert (
            evaluated.json()["triggered"] is False and evaluated.json()["evaluation"]["value"] == 0
        )
