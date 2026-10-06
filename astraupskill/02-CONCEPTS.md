# The invariants behind a CRUD application

An invariant is a rule that must remain true after every accepted operation. “The form worked when I clicked it” is an observation. “A token cannot modify another organization's dashboard” is an invariant. Mid-level engineering starts with naming these rules and deciding where to enforce them.

## Identity, tenancy and permission are different checks

E14 stores organizations and memberships separately from users. A token identifies an organization and may identify a user. Its effective permissions come from a named role plus explicit scopes. A user-backed token is also checked against the current membership on every request (`app/deps.py:57-72`); a formerly privileged token cannot continue exercising privileges removed from that membership. `test_token_rechecked_against_current_access` (`tests/test_contracts_and_auth.py:113`) is parametrized over an expired token, a disabled user, a demoted user and a removed membership, and asserts 401 for each.

Consider two users with access to dashboard IDs 12 and 19 in different organizations. A request to `/api/v1/dashboards/19` does not become authorized because the caller knows the ID. `scoped_record()` (`app/crud.py:88-97`) constrains the query by both ID and the organization derived from the authenticated principal. The payload cannot select its own organization. A cross-organization lookup returns 404, avoiding confirmation that the other organization's record exists.

Permissions still matter inside one organization. A logs reader may list saved log queries but cannot create them. A metrics writer cannot move a saved metric query to the logs module unless they also possess logs write permission. Updating a record's classification can itself cross an authorization boundary, which is why `update_record` checks write permission on the stored module *and* on the payload's module (`app/crud.py:260-262`).

An `iam:write` scope is not permission to grant arbitrary privileges. The token and user creation services require the granted permissions to be a subset of the caller's own permissions (`app/services/auth.py:137-140` for tokens). Organization provisioning additionally requires a signed-in organization administrator. Inspect [the access tests](../tests/test_contracts_and_auth.py) and explain which attack each condition prevents.

## Validation has several layers

The HTTP boundary bounds raw bytes, content type and JSON syntax. Request models validate domain shapes: a stream name, a finite metric value, an ordered timestamp window. Configuration validators inspect nested pipeline steps and alert conditions. Reference checks confirm that a routed stream exists and has the right type. Database constraints protect uniqueness and foreign keys even if two requests race.

For example, these requests fail for different reasons:

```json
{"name":"daily","type":"logs","retention_days":-1}
```

This is a schema error, answered with 422: `retention_days` is `Field(strict=True, ge=1, le=3650)` (`app/schemas.py:241`), so 0 fails as well as -1. A second attempt to create the same stream name in one organization violates `uq_stream_org_name` (`app/models.py:99`); the `IntegrityError` handler turns it into 409 (`app/errors.py:22-27`). Renaming or deleting a stream that a pipeline routes to is a domain conflict, also 409, raised by `assert_stream_unused` (`app/crud.py:148-167`). Treating all three as an unexplained 500 would hide the information the caller needs to fix the request.

Unknown fields are rejected rather than silently discarded. If a client sends `retention_day` instead of `retention_days`, accepting the request while applying the default of 14 could produce a surprising retention policy. `extra="forbid"` on `RequestModel` (`app/schemas.py:64-65`) makes that a 422 naming the unknown field.

## Transactions define the unit of success

A transaction groups related database changes into one accepted outcome. In log ingestion (`ingest_logs`, `app/services/ingestion.py:18-79`), stored events, derived metrics, pipeline run history and organization-scoped retention all happen between one `BEGIN IMMEDIATE` (`:21`) and one `db.commit()` (`:78`). If a later database operation fails, earlier writes roll back.

Pipeline failure has a separate policy. A transform works on deep copies (`app/services/pipelines.py:31`) and accumulates derived values in a per-pipeline list (`pipeline_derived`, `:108`) that joins the accepted set only after every item succeeded (`:130-133`). If one event fails with `ValueError`, `TypeError` or `HTTPException`, the `except` at `:134-139` marks the run failed and leaves `processed` as it was, so that pipeline is skipped for the whole batch and its partial derived metrics are dropped. The original batch can still be accepted. This is a deliberate fail-open domain policy, not permission for arbitrary database failures to be swallowed.

The outer ingestion transaction still controls persistence. A recorded failed transform and accepted original logs commit together. A retention failure after those rows are staged rolls everything back. [The ingestion tests](../tests/test_ingestion_transactions.py) inject that exact failure and inspect the database afterward.

SQLite permits one writer at a time. `BEGIN IMMEDIATE` reserves the write transaction before deduplication and reference checks; without it, Python's `sqlite3` would only start a transaction at the first INSERT, after the decisions were made. This avoids two requests both deciding that the same deduplication key is absent. Unique indexes (`uq_logs_org_dedupe`, `uq_metrics_org_dedupe`, `app/db.py:86-90`, and `uq_trace_span` in `app/models.py:154`) remain a second enforcement layer; application checks alone are insufficient.

## A revision protects the user's intent

A dashboard response includes `version: 3` and an ETag such as `"v3"`. To change or delete it, the client sends:

```http
PUT /api/v1/dashboards/12
Authorization: Bearer <your-token>
If-Match: "v3"
Content-Type: application/json

{"name":"Checkout health","description":"Updated runbook","layout":{},"panels":[]}
```

Missing `If-Match` produces 428. Malformed syntax produces 400. A stale revision produces 409 (`check_revision`, `app/crud.py:100-113`). The model also includes the old version in its update/delete predicate; the actual statement for that PUT is `UPDATE dashboards SET version=?, name=?, updated_at=? WHERE dashboards.id = ? AND dashboards.version = ?`. If no row matches, SQLAlchemy raises `StaleDataError`, which `app/errors.py:29-36` also answers with 409. The ORM guarantee applies to versioned instance operations, not arbitrary bulk updates; see the [SQLAlchemy versioning documentation](https://docs.sqlalchemy.org/en/20/orm/versioning.html).

The browser stores three states during conflict review (`reviewConflict`, `app/web/app.js:155-176`): the base loaded by the editor, the user's draft, and the latest server record. If only one editor changed a field, the merge can preserve that change automatically. If both changed it differently, the user must choose. JSON fields are treated as whole fields, so two unrelated changes inside one JSON object still require review. This conservative rule is easier to explain than an undocumented deep-merge algorithm.

The remaining concepts (retries, query budgets, delivery through the outbox) are in [02b](02b-CONCEPTS-BEFORE-PRACTICE-3.md); read them before practice exercise 3.
