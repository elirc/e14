# Read the application along a request path

Do not begin by memorizing every model. Pick one user action and identify the boundary crossed at each step. Creating a saved query is a good first path: the browser collects a module, name, query text and parameters; the server validates that shape; authorization checks the selected module; the database commits the row and its audit entry; the response supplies an ID and version.

The stack is FastAPI + SQLAlchemy 2 + Pydantic 2 over SQLite (`pyproject.toml`), with a dependency-free browser workspace in `app/web/`. `app/main.py` is three lines: it builds the app with `create_app()` from `app/api.py:64`.

## One request, every hop

`POST /api/v1/saved-queries` with `{"module":"logs","name":"Checkout errors","query_text":"SELECT message FROM log_events"}`:

| Step | Code | What can stop the request here |
| --- | --- | --- |
| 1. Browser builds the request | `api()` in `app/web/app.js:57-74` adds `Authorization: Bearer …`, `Content-Type`, and `If-Match` only when editing an existing record | A network failure on a write is reported as "outcome unknown", not "failed" (`app/web/app.js:64`) |
| 2. Raw ASGI boundary | `LocalHTTPBoundary.__call__`, `app/http_boundary.py:34` | 400 repeated sensitive header (`:50-58`); 403 non-local host, cross-site fetch or foreign `Origin` (`:73`, `:78`, `:81`); 415 compressed body (`:85`); 413 oversized body (`:93`, `:103`); 415 non-JSON API body (`:110`); 400 malformed, non-finite or duplicate-key JSON (`:112-121`) |
| 3. Request model | `SavedQueryRequest`, `app/schemas.py:316-320`, inheriting `extra="forbid"` from `RequestModel` (`app/schemas.py:64-65`) | 422 for unknown fields or a module outside `logs`/`metrics`/`traces` |
| 4. Authentication | `get_principal`, `app/deps.py:26` | 401 for missing/unknown/expired token (`:30-41`), a deleted org (`:43-44`), unknown scopes (`:45-47`), or a user whose membership no longer covers the token's permissions (`:57-72`) |
| 5. Authorization | `create_record` calls `permit(principal, resource.permission or payload.module, "write")`, `app/crud.py:229` → `permit`, `app/crud.py:83-85` | 403 `Missing permission logs:write` |
| 6. Write transaction | `db.execute(text("BEGIN IMMEDIATE"))`, `app/crud.py:230`, then `validate_references` (`app/crud.py:126-145`) | 503 if SQLite stays busy past the 5 s busy timeout (`app/db.py:30`, mapped in `app/errors.py:38-44`) |
| 7. Persist + audit | `apply_values` (`app/crud.py:170-177`), `db.flush()`, `write_audit_log` (`app/services/common.py:20`), `db.commit()` (`app/crud.py:232-246`) | 409 if a unique constraint fails (`app/errors.py:22-27`); the audit row rolls back with it |
| 8. Response | `serialize` (`app/crud.py:116-123`) plus `ETag: "v1"` (`app/crud.py:247`) | — |

Saved queries are stored text. Nothing in `app/` executes a saved query; ad-hoc SQL runs only through `POST /api/v1/logs/sql` and `/metrics/sql` (`app/api.py:342-385`).

## Browser and HTTP boundary

[app/web/index.html](../app/web/index.html) supplies semantic forms, labels, navigation and status regions. [app/web/styles.css](../app/web/styles.css) is the responsive layout. [app/web/app.js](../app/web/app.js) owns transient UI state: the selected resource, current record, base values, draft values, pagination offset, a `pending` flag and the merge under review.

Read `action()` (`app/web/app.js:48-56`) next to `controls()` (`:38-47`): while one request is pending, every button and input is disabled, which is how the workspace avoids out-of-order responses. Then read `api()`: a write whose connection fails sets `uncertain` (`:194`, `:204`), and Save/Delete stay disabled (`:43-44`) until `editor()` loads a record or starts a new draft, which clears the flag (`:116`).

[app/http_boundary.py](../app/http_boundary.py) runs before FastAPI parses anything. Pydantic cannot protect memory from a huge body that was already loaded, which is why the byte limit lives here. On the way out, `secured_send` (`app/http_boundary.py:131-150`) forces `Cache-Control: no-store`, `nosniff`, `no-referrer` and a strict CSP on every response except the Swagger pages.

## Routing, schemas and authorization

[app/api.py](../app/api.py) builds the application in `create_app()` (`:64`), owns the database lifespan, mounts `/assets`, and declares the non-CRUD routes: bootstrap/login/logout, orgs, users, tokens, ingestion (`:298-332`, each with an `/otlp/*` alias), search and SQL, traces, alert evaluation and pipeline runs. It includes the generated CRUD router last (`:516`).

[app/crud.py](../app/crud.py) declares five `Resource` descriptors (`:48-80`): streams, dashboards, alerts, pipelines and saved-queries. `register_resource()` (`:180`) creates list/create/get/update/delete closures for each and binds the concrete Pydantic schema into the closures' annotations before FastAPI inspects them (`:323-324`). User input never chooses a Python class.

[app/schemas.py](../app/schemas.py) describes transport contracts: unknown properties forbidden, timestamps must carry an offset (`Timestamp`, `:29`), windows ordered and at most 31 days (`:177-178`). [app/contracts.py](../app/contracts.py) validates the nested JSON that becomes executable configuration: alert conditions (`:26`) and pipeline steps (`:41`), whose six allowed step types are listed at `:49-56`.

[app/deps.py](../app/deps.py) turns a bearer token into a `Principal`. [app/permissions.py](../app/permissions.py) maps five roles to permission strings (`:3-56`); `service_account` has none, so a service token's power comes entirely from its explicit scopes. [app/services/auth.py](../app/services/auth.py) provisions organizations, users and tokens; `create_token_for_org` refuses to grant permissions the caller lacks (`:137-140`).

## Persistence and domain services

[app/models.py](../app/models.py) declares organizations, memberships, tokens, configuration, telemetry, execution history and audit records. The five configuration models each set `__mapper_args__ = {"version_id_col": version}` (for example `Stream`, `:102-103`, and `Dashboard`, `:178-179`). [app/time_types.py](../app/time_types.py) normalizes timestamps to UTC on the way into SQLite and restores the timezone on the way out (`UTCDateTime`, `:17`).

[app/db.py](../app/db.py) enables foreign keys and a busy timeout per connection (`:29-30`), creates sessions with `autoflush=False` (`:37`), and in `init_db` (`:40`) refuses to start on a legacy or incomplete schema rather than repairing it. [app/migrate.py](../app/migrate.py) is the explicit, additive migration.

[app/services/ingestion.py](../app/services/ingestion.py) runs one write transaction per ingest request. [deduplication.py](../app/services/deduplication.py) skips within-batch and already-stored duplicates and validates trace graphs. [pipelines.py](../app/services/pipelines.py) transforms deep copies and records a `PipelineRun` per pipeline. [common.py](../app/services/common.py) supplies audit, stream lookup, rate limiting, payload sizing and retention.

[queries.py](../app/services/queries.py) implements searches and aggregations; [query_safety.py](../app/services/query_safety.py) bounds materialization and sandboxes SQL. [alerts.py](../app/services/alerts.py) evaluates conditions and records delivery intent; [notification_outbox.py](../app/services/notification_outbox.py) delivers one claimed item; [app/deliver.py](../app/deliver.py) is the operator command around it.

Two things you will find that nothing calls: `upsert_dashboard` in `app/services/dashboards.py:11` and `membership_for_principal` in `app/deps.py:105`. Confirm with a search before you build on either; they are leftovers, not extension points.

## How to use this map

Draw a box for each layer, then annotate what it may trust. A schema may trust that raw JSON was bounded, but not tenant IDs supplied by a caller. A service may trust typed timestamps, but it still needs organization-scoped queries. A successful validation does not prove that a uniqueness constraint will succeed under concurrency. A recorded delivery intent does not prove that a remote receiver got the message.

**Check yourself.** Open [tests/test_crud.py](../tests/test_crud.py) beside `app/crud.py`. For each assertion in `test_full_crud_requires_current_revision_and_audits` (`tests/test_crud.py:64-92`), name the line in `app/crud.py` that produces it: the 428, the 400 for `If-Match: *`, the 409 on a stale PUT and a stale DELETE, and the three audit actions. If one assertion has no matching line, you have found either a test of the wrong layer or an undocumented assumption.
