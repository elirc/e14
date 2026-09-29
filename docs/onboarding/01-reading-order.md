> Historical onboarding note: this describes the original MVP. Read the [current learning course](../../astraupskill/README.md) for the revised CRUD, authorization, migration and transaction behavior. Exact original text is preserved under `docs/original/`.

# Recommended Reading Order

This reading path is designed for a junior developer who wants to build confidence quickly instead of drowning in details.

The strategy is:
- Start with the map of the app surface.
- Learn the safety boundaries next.
- Then trace one write path and one read path end to end.
- Only after that, branch into supporting subsystems like alerts, pipelines, or dashboards.

## Stage 0: Start With the Map

Read:
- `docs/onboarding/00-codebase-map.md`
- `README.md`

Why this comes first:
- You need a picture of the system before individual files start to feel meaningful.

Focus on learning:
- What the product does
- Which files are architectural entry points
- Where org scoping and permissions appear in the stack

Checkpoint:
- After this stage, you should be able to name the main runtime layers and explain where a request enters, where business logic lives, and where data is stored.

## Stage 1: Learn the App Boundary

Read:
- `app/api.py`
- `docs/onboarding/files/app/api.py.md`

Why this comes before the deeper services:
- This file shows the full product surface in one place.
- It tells you which behaviors exist before you study how they are implemented.

Focus on learning:
- How the FastAPI app is created
- How routes are grouped by product area
- Which routes are thin wrappers and which ones contain more local logic
- How dependencies are attached to route handlers

Checkpoint:
- After this stage, you should understand how to find the route for a feature and how to tell which service file probably contains its logic.

## Stage 2: Learn the Safety and Identity Boundary

Read:
- `app/deps.py`
- `docs/onboarding/files/app/deps.py.md`
- `app/security.py`
- `app/permissions.py`

Why this comes before the data model:
- Most important bugs here are not “wrong output” bugs. They are “wrong person got access” bugs.
- The principal and permission model shape almost every other file.

Focus on learning:
- How a bearer token becomes a `Principal`
- How permission checks are attached to routes
- Which data is trusted from the token versus looked up from the database
- What security-sensitive helpers exist already

Checkpoint:
- After this stage, you should understand how one permission check travels from route definition to a boolean allow/deny decision.

Suggested tracing exercise:
- Trace a request to `POST /api/v1/ingest/logs/json` from the route handler to the place where the caller’s organization id is first enforced.

## Stage 3: Learn the Domain Model

Read:
- `app/models.py`
- `docs/onboarding/files/app/models.py.md`
- Skim `app/db.py` and `app/config.py`

Why this comes here:
- Once you know the app boundary and the auth boundary, the data model becomes easier to read.
- The models file explains what the system believes exists in the world.

Focus on learning:
- Which tables are tenant-scoped
- Which entities are operational metadata versus telemetry records
- Which uniqueness constraints and indexes enforce important invariants
- Which fields are structured columns versus flexible JSON payloads

Checkpoint:
- After this stage, you should be able to explain the difference between a stream, a telemetry record, and a user/token identity object.

Suggested tracing exercise:
- Pick one table and explain why it has the indexes it has. Start with `log_events` or `trace_spans`.

## Stage 4: Learn the Write Path

Read:
- `app/services/auth.py`
- `docs/onboarding/files/app/services/auth.py.md`
- `app/services/ingestion.py`
- `docs/onboarding/files/app/services/ingestion.py.md`
- Skim `app/services/common.py`
- Skim `app/services/pipelines.py`

Why this comes before the read path:
- New contributors often add or modify writes first.
- Write paths reveal the system’s invariants more clearly than read paths do.

Focus on learning:
- How organizations, users, and tokens are created
- How ingestion validates input and routes to the right tables
- Where pipeline transforms can affect stored data
- Where retention, dedupe, and rate limiting enter the flow

Checkpoint:
- After this stage, you should understand one complete write path from HTTP request to committed database row.

Suggested tracing exercises:
- Trace a log ingestion request from `app/api.py` through `app/services/ingestion.py` into `log_events`.
- Trace what happens when a pipeline step fails during ingestion.

## Stage 5: Learn the Read Path

Read:
- `app/services/queries.py`
- `docs/onboarding/files/app/services/queries.py.md`
- Skim `app/services/alerts.py`
- Skim `app/services/dashboards.py`

Why this comes after the write path:
- Read paths are more subtle because they mix correctness, performance, and product ergonomics.
- It helps to know how data got into the database before studying how it is retrieved.

Focus on learning:
- How search endpoints enforce time bounds and row/scan caps
- How SQL access is constrained to org-scoped in-memory subsets
- How metrics aggregation and the PromQL-like parser work
- How trace detail builds higher-level views like span trees and service maps

Checkpoint:
- After this stage, you should understand the main tradeoff pattern in this repo: simple MVP implementations with explicit safety rails.

Suggested tracing exercises:
- Trace one logs query from route to returned JSON.
- Trace one trace-detail request from `trace_id` lookup to correlated logs.
- Trace an alert test run and identify which query path it reuses.

## Stage 6: Learn What the Team Protects With Tests

Read:
- `tests/test_mvp.py`

Why this is the final stage:
- Tests make more sense once you already know the code they are protecting.
- They teach which failures the current codebase treats as high risk.

Focus on learning:
- Which behaviors are treated as product-critical
- How the app is instantiated in tests with custom settings
- How end-to-end tests exercise multiple layers at once

Checkpoint:
- After this stage, you should be able to propose one new test for a future change and explain which invariant it protects.

## Files to Read After the Core Path

These are important, but not the first six files I would put in front of a junior developer:

- `app/schemas.py`: useful when adding endpoints or request validation
- `app/services/common.py`: useful when changing cross-cutting rules
- `app/services/pipelines.py`: useful when changing transform behavior
- `app/services/alerts.py`: useful when changing evaluation or notifications
- `app/services/dashboards.py`: useful when changing dashboard persistence semantics

## How to Read Actively

- Keep one concrete request in mind while reading. “How does a log event get stored?” is better than “understand ingestion.”
- Notice which layer owns each decision.
- When you see a helper, ask whether it exists for convenience, safety, reuse, or all three.
- When you see a tradeoff, write down what the simpler alternative would have been.

## Good First Tracing Exercises

### Exercise 1: Trace one request from entry point to persistence

Use:
- `POST /api/v1/ingest/logs/json`

Try to answer:
- Where is auth enforced?
- Where is tenant scope enforced?
- Where can the payload be rejected?
- Where could a derived metric be emitted?

### Exercise 2: Trace one permission check through the stack

Use:
- `POST /api/v1/tokens`

Try to answer:
- Which route requires the permission?
- Which dependency enforces it?
- Which role is expected to have it?

### Exercise 3: Trace one query from user input to shaped output

Use:
- `POST /api/v1/traces/search`

Try to answer:
- Which inputs are handled in SQLAlchemy filters?
- Which filters are applied in Python after rows load?
- What assumptions does the result-shaping code make?

### Exercise 4: Trace one “same behavior, different feature” reuse path

Use:
- `POST /api/v1/alerts/{alert_id}/test`

Try to answer:
- Which existing query service does the alert reuse?
- What benefits and risks come from that reuse?

## Observed Facts vs Inference

### Observed from code

- The code is intentionally readable from the route layer inward.
- The main safety boundaries are auth, permissions, and organization scope.
- Tests exercise API-level flows rather than only unit-level helpers.

### Inference / likely intent

- The best way to learn this codebase is by following a few representative flows instead of reading files alphabetically.
- The author optimized for a junior developer being able to trace behavior without advanced framework knowledge.
