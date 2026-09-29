# Verification scope and reproducible checks

The accompanying [evidence record](evidence.json) contains the final recorded counts and outcomes for this delivery. It distinguishes the Python regression suite, the real browser workflow, and packaging/setup checks. The counts describe the checked delivery, not an assertion that every future edit will preserve those results.

## What was exercised

The Python suite covers the original organization's telemetry workflows and the new boundaries: strict schemas, malformed password hashes, current user access, privilege escalation, UTC persistence, explicit migration, optimistic versions, tenant-scoped CRUD, pagination, reference protection, duplicate ingestion, transaction rollback, trace cycles, SQL restrictions, query correctness and notification outbox state transitions.

The original five tests were retained. The pipeline safety test now creates a supported transform that fails on a runtime value, rather than storing an unknown step name. Unknown steps are rejected at configuration creation. Exact original text is preserved under [docs/original](../docs/original/tests/test_mvp.py.txt), making the changed expectation inspectable.

The browser harness uses a real FastAPI HTTP server, a temporary SQLite file and two Chromium tabs. It verifies bootstrap, in-memory sessions, dashboard creation, stale-write rejection, draft retention, explicit conflict resolution, invalid JSON handling, pagination, safe text rendering, telemetry ingestion/search, responsive layouts, deletion, logout and reload behavior. Screenshots in [images/desktop.png](images/desktop.png) and [images/mobile.png](images/mobile.png) were inspected for layout and readability. Browser console exceptions are treated as failures.

Packaging checks verify that the distributable contains the browser files and imports correctly outside the source checkout. The package pins the direct versions used during verification; it is not a fully locked operating-system image or a guarantee about every transitive dependency on every future Python version.

## Reproduce the checks

From an installed development environment:

```powershell
python -m pytest -q
python -m ruff check app tests scripts
python -m ruff format --check app tests scripts
python -m playwright install chromium
python scripts/check_browser.py --output browser-results-new
```

Use a new browser output directory. The script creates and removes its own temporary database, records its child process, and stops that process. It does not reset your existing database. The test fixture similarly uses pytest's temporary directories.

## Important practical limits

This remains a local, single-node SQLite learning application. It has no public deployment configuration, distributed rate limiter, multi-worker scheduler, email transport, account recovery flow or rendered dashboard chart engine. User and token provisioning remain API workflows; the browser concentrates on the five configuration resources and telemetry exploration. The `/otlp` aliases use the project's JSON envelopes and are not full OpenTelemetry protocol support.

No real webhook or Slack message was sent during verification. Outbox tests use fake senders and mocked DNS. The operator sender validates HTTPS destinations, requires an allowlist, rejects non-public DNS results and connects to the checked address. Live provider acceptance, internet reliability and production delivery throughput were not tested. A crashed claim can remain `sending`; an ambiguous request can remain `uncertain`. Neither is automatically replayed.

Existing user databases were not opened or migrated during this improvement. Migration behavior was verified against synthetic historical schemas. The original project requires an explicit migration for an existing database, or a separate fresh learning database. Legacy naive timestamps are interpreted as UTC because the original offset may already have been lost.

CRUD writes use revisions, but create requests do not have general operation receipts. Inspect state after an uncertain write before retrying. JSON conflict resolution works at field granularity. Offset pagination is stable by ID for a stable dataset and is not a snapshot guarantee during concurrent insertions or deletions.

When you extend the project, update this record with checks you actually ran. Keep implemented guarantees separate from future exercises, historical documentation and untested deployment assumptions.
