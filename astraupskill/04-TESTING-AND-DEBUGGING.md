# Build evidence from failures you can explain

Run tests against disposable data. The automated tests construct a new SQLite file under pytest's temporary directory: `make_client` (`tests/test_mvp.py:11-25`) builds `Settings` with `database_url` inside `tmp_path` and `testing=True`, which also lets the HTTP boundary accept the test client's `testserver` host (`app/http_boundary.py:63-64`). The browser harness starts its own server with a new temporary database and stops only that server when finished. Neither workflow needs your normal `data/e14.db` file.

## Start with focused feedback

After installing the development dependencies, use:

```powershell
.\.venv\Scripts\python -m pytest -q tests/test_crud.py
.\.venv\Scripts\python -m pytest -q tests/test_ingestion_transactions.py
.\.venv\Scripts\python -m pytest -q tests/test_query_safety.py
.\.venv\Scripts\python -m ruff check app tests scripts
.\.venv\Scripts\python -m ruff format --check app tests scripts
```

The first command exercises all five CRUD resources. The second checks duplicate requests, partial transform failures, transaction rollback, trace cycles and organization-scoped retention. The third checks SQL restrictions and query correctness. Once your focused checks pass, run the complete suite with `python -m pytest -q`. It is slow (each case boots an app and a fresh database; a full run took about six and a half minutes on a laptop in October 2026), so do not repeat it without a code change, failure or unresolved concern that justifies it. Use `-k` to run one case, for example `python -m pytest -q tests/test_crud.py -k panel_only`.

What the suite contains, counted with `python -m pytest --collect-only -q` on 2026-10-06 (62 test functions; 10 `parametrize` decorators expand them to 106 cases, all passing):

| File | Cases | What it pins |
| --- | --- | --- |
| `test_contracts_and_auth.py` | 30 | strict schemas, password-hash parsing, token re-checks, privilege escalation |
| `test_query_safety.py` | 17 | SQL authorizer, interruption, filter-before-limit, trace correlation |
| `test_http_boundary.py` | 15 | host/origin rules, raw JSON, size and content-type limits, security headers |
| `test_notification_outbox.py` | 12 | simulated vs pending deliveries, single claim, `uncertain`, DNS rejection |
| `test_crud.py` | 10 | revision ladder and audit for five resources, tenancy, pagination, references |
| `test_ingestion_transactions.py` | 10 | dedupe before transform, fail-open, rollback, concurrency, trace cycles |
| `test_database_foundation.py` | 6 | foreign keys, UTC round trip, explicit migration refusals |
| `test_mvp.py` | 5 | the original project's five tests, kept |
| `test_trace_alert_stream.py` | 1 | a trace alert respects its selected stream |

For browser verification:

```powershell
.\.venv\Scripts\python -m playwright install chromium
.\.venv\Scripts\python scripts/check_browser.py --output browser-results-01
```

Choose an output directory that does not already exist. The harness refuses to overwrite prior evidence. It records a server log, the child process ID and port, screenshots, and a result file. `ASTRA_BROWSER_EXECUTABLE` can point to an already installed compatible Chromium executable. Do not substitute a mocked browser test for this workflow when evaluating the real request path.

## Interpret status codes as different failure categories

| Status | Example | What to investigate |
| --- | --- | --- |
| 400 | Malformed SQL, duplicate JSON property, bad `If-Match` syntax | Syntax or unsupported operation |
| 401 | Expired token or removed membership | Authentication and current identity |
| 403 | Metrics writer edits a logs query; non-local `Host` or cross-site request | Permission required by the resource, or the local-only boundary |
| 408 | SQL query exceeded its time budget | The query, not the server (`app/services/query_safety.py:96-99`) |
| 404 | Another organization's record ID | Tenant scope or missing record |
| 409 | Duplicate name, referenced stream, stale edit | Conflict with current state |
| 413 | Raw or ingestion payload too large | Request size and batch splitting |
| 415 | `Content-Encoding: gzip`, or a non-JSON body on `/api/` | The client's request encoding |
| 422 | Negative retention, unknown pipeline step | Request/domain contract |
| 428 | Missing `If-Match` | Load the record's current revision |
| 429 | Ingestion rate exceeded | Client request frequency |
| 503 | Database unavailable or busy (`OperationalError`, `app/errors.py:38-44`) | Local process and database access |

A 409 does not justify blindly retrying the same write. First determine whether it represents a duplicate, a reference constraint or a stale version. The browser opens merge review only when a newer record version actually exists (`app/web/app.js:157`); a 409 from a duplicate name re-throws as a plain error. A failed network connection is different again: inspect current state because the transaction's outcome may be unknown.

## Debug one request without exposing credentials

Use the browser Network panel to inspect the request method, path, request body, response status and ETag. Do not paste a bearer token into screenshots, issue reports or shared logs. Validation responses intentionally omit submitted values. A useful bug report says “PUT dashboard 12 with version 3 returned 409 after another tab saved version 4” and includes the expected state transition.

For ingestion, inspect four outcomes: the response counts, stored telemetry, pipeline run history and derived metrics. A successful HTTP response alone does not prove deduplication. The concurrent retry test (`test_concurrent_duplicate_ingest_is_idempotent`, `tests/test_ingestion_transactions.py:142`) sends two requests with the same key from two threads behind a barrier and asserts exactly one stored log and one derived metric. And a success response does not prove storage either: an event older than its stream's retention is counted as accepted and then deleted in the same transaction (practice exercise 4).

For SQL timeouts, distinguish the scan budget from the execution budget. A request can be rejected with 400 before SQLite evaluates the SELECT because too much source telemetry falls inside the time window (`_scan_guard`, `app/services/queries.py:30-35`). Another request can pass the scan cap but time out with 408 while joining the bounded subset. Both protections are needed.

## Migrate existing data explicitly

The migration adds version columns and uniqueness indexes. It does not delete duplicate events, rewrite telemetry, change passwords or reset the database. It refuses incomplete schemas, broken foreign keys, case-insensitive duplicate emails and duplicate log/metric deduplication keys. Correcting such historical inconsistencies is a separate data decision.

Stop all application and delivery processes using the database before taking a backup. A SQLite database may have associated journal/WAL state; a consistent SQLite backup is preferable to copying only the main file while a process is active. One explicit Python backup example, run from the project directory after stopping the app, is:

```python
from pathlib import Path
import sqlite3

source = Path('data/e14.db').resolve()
target = Path('private-backups/e14-before-v2.db').resolve()
assert source.is_file(), 'Choose the existing database explicitly'
target.parent.mkdir(parents=True, exist_ok=True)
with target.open('xb'):
    pass  # Reserve a new destination; never overwrite an existing backup.
reader = sqlite3.connect(source.as_uri() + '?mode=ro', uri=True)
writer = sqlite3.connect(target)
try:
    reader.backup(writer)
finally:
    writer.close()
    reader.close()
```

If this example fails, investigate and choose a new destination before retrying; a partially created target is not a verified backup. Confirm the backup opens and passes `PRAGMA integrity_check` before proceeding. Keep it private because it includes application data and credential hashes.

Then set `OBS_DATABASE_URL` to the exact existing database path and run `python -m app.migrate --apply`. Startup will accept the migrated schema. The migration's own tests use synthetic historical schemas and verify that rejected migrations preserve rows and leave version columns unapplied.

Old SQLite timestamps may have lost their original timezone offset before this improvement. The application treats legacy naive values as UTC; it cannot reconstruct information that was never stored. New timestamps must include an offset and are normalized before persistence. If historical timezone interpretation matters, investigate that dataset before using it for comparisons.

## Review a test's strength

Ask what would make the test fail. A test that merely calls the same helper twice may mirror the implementation. A stronger test describes externally observable behavior: another tenant gets 404; a stale version cannot overwrite a record; an injected failure leaves no partial telemetry; a private webhook DNS address is rejected before connecting. Use [VERIFICATION.md](VERIFICATION.md) to separate these guarantees from untested deployment claims.
