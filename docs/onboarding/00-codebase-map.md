> Historical onboarding note: this describes the original MVP. Read the [current learning course](../../astraupskill/README.md) for the revised CRUD, authorization, migration and transaction behavior. Exact original text is preserved under `docs/original/`.

# Codebase Map

## What Kind of Application This Is

This repository is a backend-first observability platform MVP built with FastAPI, SQLAlchemy, and SQLite.

Observed from code:
- The app exposes HTTP APIs for authentication, organization management, ingestion, querying, dashboards, alerts, and pipelines.
- Telemetry is stored in relational tables with some JSON columns for flexible payload data.
- The current runtime is single-process and single-node. App state such as rate limiting and retention cadence lives in memory on the FastAPI app object.

Inference / likely intent:
- The code is organized to prove product behavior first, with seams that could later split into dedicated ingest, query, alert, or worker services.
- The architecture favors simple local deployment over horizontal scalability right now.

## Major Architectural Layers

### 1. API / transport layer

Main file: `app/api.py`

Responsibilities:
- Create the FastAPI application.
- Register all HTTP routes.
- Translate HTTP concerns into service calls.
- Apply auth and permission dependencies at route boundaries.

Why it exists:
- It keeps the HTTP layer explicit and easy to trace.
- A junior developer can see almost the entire product surface in one place.

### 2. Dependency and security boundary

Main files: `app/deps.py`, `app/security.py`, `app/permissions.py`

Responsibilities:
- Open and close database sessions per request.
- Resolve bearer tokens into an authenticated principal.
- Enforce RBAC-style permission checks.
- Hash passwords and tokens.

Why it exists:
- Security-sensitive logic is concentrated near request entry points instead of being scattered through business code.

### 3. Domain and persistence layer

Main files: `app/models.py`, `app/db.py`

Responsibilities:
- Define tables, relationships, indexes, and uniqueness constraints.
- Encode the core domain entities: organizations, streams, telemetry records, dashboards, alerts, pipelines, and audit logs.
- Initialize the database and SQLAlchemy session factory.

Why it exists:
- The data model is the shared language of the app. Many higher-level rules make sense only after you understand which tables are org-scoped and how telemetry types differ.

### 4. Business logic / service layer

Main directory: `app/services/`

Responsibilities:
- Authentication and organization setup.
- Telemetry ingestion.
- Query execution and result shaping.
- Pipelines, dashboards, and alerts.
- Shared operational rules such as retention and audit logging.

Why it exists:
- It keeps routes thinner and makes major flows testable without a web server.

### 5. Validation and contract layer

Main file: `app/schemas.py`

Responsibilities:
- Define request shapes and a few response contracts.
- Turn incoming JSON into Python types such as `datetime`.

Why it exists:
- It prevents API handlers from manually unpacking raw request dictionaries everywhere.

### 6. Tests as architecture evidence

Main file: `tests/test_mvp.py`

Responsibilities:
- Verify tenant isolation.
- Verify ingestion validation and query guardrails.
- Verify trace/log correlation.
- Verify alert deduping.
- Verify pipeline failure safety.

Why it exists:
- The tests show which behaviors the codebase treats as important enough to protect.

## Major Runtime Boundaries

Observed from code:
- HTTP API boundary: FastAPI routes are the only exposed runtime boundary in this repo.
- Database boundary: SQLAlchemy sessions persist metadata and telemetry to SQLite.
- In-memory process state: rate limiting and retention scheduling use `app.state`.
- External notification boundary: alerts may attempt outbound HTTP webhook or Slack-style POST requests.
- Internal service boundaries: route handlers call service modules rather than writing all logic inline.

Not currently observed:
- Separate background workers
- Queues
- WebSockets
- Cache tier
- Frontend runtime

Inference / likely intent:
- Alerts and pipelines are implemented in a way that could later move into background jobs, but currently execute in-process.

## Important Directories and Responsibilities

### `app/`

The main application package.

- `api.py`: route registration and app factory
- `config.py`: environment-driven settings
- `db.py`: engine/session setup and schema creation
- `deps.py`: request-scoped dependencies for DB and auth
- `models.py`: persistent data model
- `permissions.py`: role-to-permission mapping
- `schemas.py`: API request/response contracts
- `security.py`: password/token hashing and principal creation helpers

### `app/services/`

Business logic grouped by behavior.

- `auth.py`: bootstrap, org creation, login, user/token management
- `common.py`: shared helpers like audit logging, retention, payload guards, stream lookup
- `ingestion.py`: write-side telemetry flows
- `queries.py`: read-side telemetry flows
- `pipelines.py`: transformation pipeline execution
- `alerts.py`: alert evaluation and notification dispatch
- `dashboards.py`: dashboard persistence helpers

### `tests/`

Architecture-focused tests for the MVP’s most important promises.

### `docs/`

Currently the onboarding docs you asked for. There were no pre-existing onboarding docs in the repo when this set was created.

## How Data Flows Through the App

### Request flow in general

1. A request enters a FastAPI route in `app/api.py`.
2. FastAPI resolves dependencies from `app/deps.py`.
3. The bearer token becomes a `Principal` with an organization id, role, and scopes.
4. Pydantic models from `app/schemas.py` validate and coerce request data.
5. A service function performs the real work.
6. SQLAlchemy models in `app/models.py` are read or written.
7. The route returns a plain JSON response.

### Ingestion flow

Example: `POST /api/v1/ingest/logs/json`

1. `app/api.py` validates a `LogsIngestRequest`.
2. `require_permission("logs", "write")` ensures the caller can ingest logs.
3. `app/services/ingestion.py` resolves the stream and checks rate limits.
4. Shared guards from `app/services/common.py` validate payload size.
5. `app/services/pipelines.py` can transform, redact, filter, reroute, or derive metrics.
6. Log events are inserted into `log_events`.
7. Derived metrics, if any, are inserted into `metric_points`.
8. Retention enforcement may delete older rows after the write.

### Query flow

Example: `POST /api/v1/logs/search`

1. `app/api.py` validates a `SearchRequest`.
2. Permission checks ensure `logs:read`.
3. `app/services/queries.py` enforces the time range invariant.
4. The service constrains the query to the caller’s organization.
5. Guardrails limit how much data the request may scan or return.
6. Results are shaped into API-friendly JSON, including histograms and field lists.

### Auth flow

Example: `POST /api/v1/auth/login`

1. The login route passes credentials to `app/services/auth.py`.
2. Password verification uses helpers in `app/security.py`.
3. Organization membership is checked before issuing a token.
4. A hashed token is stored in `api_tokens`.
5. Later requests resolve that token in `app/deps.py`.

## Key Concepts and Invariants

### Organization scope is the main safety boundary

Observed from code:
- Most important tables include `organization_id`.
- Route handlers almost always pass through a `Principal`.
- Queries filter by `principal.organization_id`.

Why this matters:
- Multi-tenancy is the most important correctness property in this codebase.
- If org-scoping is missing in one query or write path, data isolation breaks.

### Streams are first-class, not just tags

Observed from code:
- Streams have their own table.
- Telemetry rows point to a `stream_id`.
- Stream type is validated against logs, metrics, or traces.

Why this matters:
- Stream-level retention and ingestion settings are part of the product model.

### Validation happens before business logic, but not every invariant lives in schemas

Observed from code:
- `schemas.py` handles shape validation and basic typing.
- Services still enforce deeper rules like retention, auth membership, dedupe, and query complexity.

Why this matters:
- A valid JSON body can still represent an invalid business action.

### Query time ranges are required for heavy read paths

Observed from code:
- Query services call `validate_time_range`.
- Search and SQL endpoints require start/end times.

Why this matters:
- Time-bounded access is a practical safety valve for observability workloads.

### Pipelines fail open

Observed from code:
- `app/services/pipelines.py` catches exceptions, marks the run failed, and keeps the original items flowing.

Why this matters:
- The system prefers continued ingestion over strict transform success.

Inference / likely intent:
- This is a product choice to avoid observability blind spots when a pipeline misbehaves.

## Where a Junior Dev Should Be Careful

- Do not add new read or write paths without explicit organization scoping.
- Do not assume Pydantic validation is enough. Many important checks live in services.
- Be careful with timestamps and timezone awareness, especially with SQLite.
- Notice that some filtering happens in Python after rows are loaded. That affects correctness and performance tradeoffs.
- Remember that `app.state` is process-local. It is simple for MVP use, but not distributed-safe.
- Treat token and password handling as security code, not convenience code.

## Big Picture Risks / Complexity Hotspots

- `app/api.py` is becoming a “god file” for routes. This is acceptable for an MVP, but it increases coordination cost as features grow.
- `app/models.py` mixes many product areas in one schema file. That helps discoverability early, but domain complexity will eventually make this harder to change safely.
- `app/services/queries.py` is the trickiest file for programming judgment. It balances tenant safety, flexible querying, and bounded execution.
- Pipeline behavior is flexible and cross-cutting. Small changes there can affect ingestion, alerting, and derived metrics.
- The current rate limiting and retention scheduling are in-memory. That is easy to understand, but not robust for clustered deployment.

## Observed Facts vs Inference

### Observed from code

- The application is currently backend-only.
- The runtime is single-process FastAPI with SQLite by default.
- The product surface includes logs, metrics, traces, dashboards, alerts, pipelines, tokens, and organizations.
- Tests focus on isolation, limits, correlation, deduping, and failure safety.

### Inference / likely intent

- The repo is structured to evolve into a larger system without requiring a rewrite of every API contract.
- Streams and org scoping are intended to remain stable design choices even if storage and deployment get more sophisticated.
