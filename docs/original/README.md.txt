# E14 Observability Platform

Single-node MVP for a multi-tenant observability platform covering logs, metrics, traces, dashboards, alerts, and pipelines.

## What is included

- Multi-organization tenancy with org-scoped tokens
- Bootstrap setup flow for the first org admin
- Log, metric, and trace ingestion APIs
- Log search plus bounded SQL over scoped subsets
- Metrics aggregation, SQL, and a small PromQL-like surface
- Trace search and trace-detail correlation with logs
- Dashboard, alert, token, stream, and pipeline APIs
- Basic real-time ingestion pipelines with execution history
- Local-disk SQLite storage with retention enforcement hooks
- Tests for tenant isolation, ingestion validation, query limits, alert deduping, trace correlation, and pipeline safety

## Quick start

```bash
python -m pip install -e .[dev]
uvicorn app.main:app --reload
```

Open the API docs at `http://127.0.0.1:8000/docs`.

## Bootstrap the first org

`POST /api/v1/setup/bootstrap`

```json
{
  "org_name": "Acme",
  "org_slug": "acme",
  "email": "admin@acme.test",
  "password": "change-me-now",
  "display_name": "Acme Admin"
}
```

The response includes a bearer token scoped to the new organization.

## Design notes

- This MVP uses SQLite on local disk for both metadata and queryable telemetry.
- Tokens are hashed at rest.
- Every query path enforces org scope and time-range requirements.
- The SQL endpoints execute only against isolated, in-memory subsets to keep tenant boundaries intact.
- Pipeline failures are recorded but do not block ingestion.

## Environment variables

- `OBS_DATABASE_URL` default: `sqlite:///./data/e14.db`
- `OBS_DATA_DIR` default: `./data`
- `OBS_QUERY_ROW_LIMIT` default: `1000`
- `OBS_QUERY_SCAN_LIMIT` default: `50000`
- `OBS_INGEST_MAX_PAYLOAD_BYTES` default: `1048576`
- `OBS_RATE_LIMIT_PER_MINUTE` default: `600`

## Tests

```bash
pytest
```
