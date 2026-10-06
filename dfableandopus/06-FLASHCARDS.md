# Flashcards

Forty-two cards. Cover the right column. Where a card names a Python construct, say the Node or .NET equivalent too.

| Question | Answer |
|---|---|
| Which function enforces tenancy, and where? | `scoped_record` at `app/crud.py:88` |
| What status does a record belonging to another organization return? | 404, not 403, so the id is not confirmed to exist |
| Which function registers all five CRUD resources? | `register_resource(router, resource)` at `app/crud.py:180` |
| Name the five configuration resources | streams, dashboards, alerts, pipelines, saved queries |
| Status when `If-Match` is absent | 428 Precondition Required |
| Status when `If-Match` is present but malformed | 400 |
| Status when `If-Match` parses but is stale | 409 |
| The exact `If-Match` pattern | `"v[1-9][0-9]{0,15}"`, matched with `re.fullmatch` |
| Why `[1-9]` first in that pattern? | Versions start at 1, so a leading zero is invalid |
| What headers do single-record reads, creates and updates return? | `ETag: "v<version>"`, plus `Cache-Control: no-store` (lists return `X-Total-Count` instead of an ETag) |
| The SQLAlchemy construct for optimistic concurrency | `__mapper_args__ = {"version_id_col": version}`, e.g. `app/models.py:103` and `:179` |
| Its Prisma equivalent | `updateMany({ where: { id, organizationId, version }, data: { version: { increment: 1 } } })`, treating `count: 0` as 409 |
| Its EF Core equivalent | `[ConcurrencyCheck] int Version` or `[Timestamp] byte[] RowVersion`, catching `DbUpdateConcurrencyException` |
| What are the two independent stale-write guards protecting against? | The header catches a client with an old view; the version column catches a commit between our read and our commit |
| Why does an equal-value write still bump the version? | Panel-only edits change a dashboard without touching its columns, so the version is about the record, not the values (`app/crud.py:266-268`) |
| Which test pins that? | `test_panel_only_change_advances_dashboard_revision`, `tests/test_crud.py:190` |
| What is the first statement in `update_record`? | `db.execute(text("BEGIN IMMEDIATE"))`, `app/crud.py:258` |
| Why `IMMEDIATE` rather than the default? | SQLite defers the write lock to the first write; `IMMEDIATE` takes it up front so the decision-making read is inside the write transaction |
| The Pydantic setting that rejects unknown fields | `model_config = ConfigDict(extra="forbid")` |
| Its Zod and ASP.NET equivalents | `.strict()`; `JsonSerializerOptions { UnmappedMemberHandling = Disallow }` |
| Status for an unknown field in the body | 422, FastAPI's validation-error default |
| `limit` and `offset` bounds on list endpoints | `Query(20, ge=1, le=100)` and `Query(0, ge=0, le=10000)`, `app/crud.py:186-187` |
| Where is `X-Total-Count` computed relative to pagination? | Before it, from a subquery of the same filtered select, `app/crud.py:205-206` |
| What pagination guarantee is explicitly not claimed? | Snapshot stability; rows move between pages under concurrent inserts or deletes |
| Which middleware class runs before FastAPI? | `LocalHTTPBoundary`, `app/http_boundary.py:30` |
| Status for a repeated `Authorization` or `If-Match` header | 400, `app/http_boundary.py:50-58` |
| Status for `Content-Encoding: gzip` | 415, `app/http_boundary.py:84-85` |
| Status when declared `Content-Length` exceeds the limit | 413, before the body is read, `app/http_boundary.py:92-93` |
| The two deduplication scopes in `unseen_items` | The `seen` set for duplicates within the batch; a scoped query for duplicates from earlier batches |
| The dedupe key for a trace span | The pair `(trace_id, span_id)`, `app/services/deduplication.py:14` |
| What happens to an ingest item with no dedupe key? | It is always kept; deduplication is opt-in by the client |
| Why is `organization_id` in the dedupe query? | Otherwise one tenant's key suppresses another's event, which is cross-tenant data loss with no permission violation |
| The five outbox states | `pending`, `sending`, `sent`, `failed`, `uncertain` |
| How is an outbox item claimed exactly once? | Conditional `UPDATE ... WHERE status = 'pending'`; `rowcount != 1` means another worker won, `app/services/notification_outbox.py:78-84` |
| Which exception maps to `failed` and why? | `ValueError`, because validation fails before any packet leaves |
| Which maps to `uncertain` and why? | Every other exception, because the receiver may have accepted the request before the connection broke |
| What makes `uncertain` solvable for the receiver? | `delivery_id` is included in the payload, `app/services/notification_outbox.py:85` |
| The DNS defence in `send_https` | Resolve once, reject if any address is not `is_global`, connect to the checked IP while keeping the hostname for TLS |
| Four things the query sandbox bounds | Permitted actions (authorizer), engine limits including 100,000 VDBE ops, wall time via a progress handler producing 408, and 8 MiB of result bytes |
| The test that proves the sandbox is not a blocklist | `test_sql_keywords_in_string_literals_are_valid`, `tests/test_query_safety.py:20` |
| The suite's two counts and what each means | 62 test functions, describing behaviours; 106 collected cases, after ten `parametrize` uses |
| What does the browser harness use, and what does it prove? | Two real Chromium tabs against a live FastAPI server and a temporary SQLite file; the 409 conflict, the surviving draft and the explicit merge |
| Which environment variable silently overrides `OBS_DATA_DIR`? | `OBS_DATABASE_URL` |
