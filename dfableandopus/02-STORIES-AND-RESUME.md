# Stories, resume bullets and the spoken summary

## Story 1: two tabs, one dashboard

**Situation.** An observability service where several operators in the same organization edit the same dashboard configuration. The original implementation had a plain PUT: last write wins, silently.

**Task.** Make a concurrent edit safe without making the interface unusable.

**Action.** I made the record's version part of the HTTP contract rather than an internal column. Every single-record read and successful write returns `ETag: "v<n>"`, and every mutating request must present it as `If-Match`. `check_revision` at `app/crud.py:100` gives three different answers to three different situations: 428 when the header is absent, because the client never loaded the record and has nothing to be stale about; 400 when it does not match the pattern `"v<digits>"`, because the client is broken; and 409 when it parses but does not equal the current version, because the client is fine and the world moved. Underneath, every versioned model carries `__mapper_args__ = {"version_id_col": version}` (`app/models.py:103`, `app/models.py:179`), so SQLAlchemy puts the old version into the `UPDATE`'s `WHERE` clause and catches a commit that landed after our own read. I chose deliberately not to merge on the server: the browser computes a field-level three-way merge and the "apply reviewed merge" button updates the form without saving, so a human decides and the following save is still revision-protected.

**Result.** The conflict path is verified by a real browser, not a mock: `scripts/check_browser.py` runs two Chromium tabs against a live FastAPI server and a fresh SQLite file, asserts the losing tab's draft survives the 409, that the API still holds the winning tab's value, and that the explicit resolution produces the expected version and fields.

## Story 2: the delivery that might have arrived

**Situation.** Alert notifications go out as webhooks to customer-controlled endpoints. The first version sent them inline, with `urllib.request.urlopen`, from the HTTP request that evaluated the alert (`docs/original/app/services/alerts.py.txt:93-100`).

**Task.** Make delivery durable and make the failure semantics honest.

**Action.** I moved delivery into an outbox table written in the same transaction as the alert, with an explicit operator-triggered drain in `deliver_one` (`app/services/notification_outbox.py:70`) that is never reachable from HTTP. The claim is a conditional update from `pending` to `sending` where `rowcount != 1` means somebody else already claimed it, and the claim commits and the session closes before the network call, so no transaction is held open across a socket. The part I spent longest on was the outcome mapping. A `ValueError` is raised by validation before any packet leaves, so it becomes `failed`. Any other exception means the receiver may have accepted the request before the connection broke, so it becomes `uncertain` and is not retried, with the reasoning written as a comment at `app/services/notification_outbox.py:93-96`. To make that state solvable rather than just honest, the payload carries `delivery_id`, which is the key a receiver needs to deduplicate.

**Result.** `test_queued_delivery_is_durable_and_claimed_once` and `test_uncertain_delivery_is_not_automatically_retried_or_deleted` (`tests/test_notification_outbox.py:91` and `:119`) pin both halves, and `astraupskill/VERIFICATION.md` states plainly that a crashed claim can remain `sending` and that no real webhook was ever sent during verification.

## Story 3: a query surface you can actually expose

**Situation.** The `/api/v1/logs/sql` and `/api/v1/metrics/sql` endpoints let users run SQL against their own telemetry. That is a feature request that usually turns into an incident.

**Task.** Allow arbitrary read queries without allowing arbitrary work.

**Action.** I refused to filter strings. Instead `execute_subset` (`app/services/query_safety.py:58`) installs a SQLite authorizer callback, so the engine decides what actions are permitted rather than a regex deciding what text looks dangerous; sets six engine limits including a 10,000-character SQL length, expression depth 50, ten compound selects and 100,000 VDBE operations (`app/services/query_safety.py:62-67`); installs a progress handler so a runaway query is interrupted rather than waited on; and fetches at most the caller's `limit` rows. Separately, `bounded_rows` (`app/services/query_safety.py:40`) serializes each row and stops at 8 MiB (`app/services/query_safety.py:10`), which is the budget a row count alone does not give you when a JSON column is large.

**Result.** The test that proves the approach is the one that would fail under a blocklist: `test_sql_keywords_in_string_literals_are_valid` (`tests/test_query_safety.py:20`) requires a query containing `DROP` inside a string literal to succeed. `test_cross_join_query_is_interrupted` (`tests/test_query_safety.py:52`) and `test_unsupported_sql_is_controlled_error_and_connection_closes` (`:43`) cover the other direction.

## Resume bullets

- Designed and shipped optimistic concurrency across five CRUD resources in a FastAPI service, exposing record versions as `ETag`/`If-Match` with distinct 428, 400 and 409 responses and an ORM-level version predicate as a second, independent guard.
- Built a durable notification outbox with a single-claim conditional update and an explicit `uncertain` terminal state for ambiguous network failures, embedding a delivery id in the payload so receivers can deduplicate instead of relying on sender retries.
- Hardened an operator webhook sender against DNS rebinding by resolving once, rejecting any non-global resolved address, and connecting to the checked IP while retaining the hostname for TLS verification, behind an HTTPS-only, port-443, allowlisted-host check.
- Replaced string-based SQL filtering on a user-facing query surface with a SQLite authorizer callback plus six engine limits, an interrupt-driven timeout and an 8 MiB serialized-result budget, verified by a test requiring SQL keywords inside string literals to remain valid.
- Made ingestion idempotent by deduplicating within the batch and against stored rows before transformation, inside one transaction, so a retried batch emits derived metrics once and a failing transform leaves no partial derived data.
- Corrected the project's reported verification figures to 62 test functions collecting 106 cases and rewrote the evidence record to separate the Python suite, the Chromium workflow and packaging checks, with an explicit list of what each does not establish.

## 60-second spoken summary

"E14 is a multi-tenant observability service, FastAPI over SQLite, where you configure streams, dashboards, alerts, pipelines and saved queries and then ingest and query logs, metrics and traces. The interesting work is not the CRUD, it is the invariants around it. Tenancy is one function, so no route can forget it, and a foreign record is a 404 rather than a 403 so the id is not confirmed. Every mutating request is conditional: you send back the version you saw, and you get 428, 400 or 409 depending on which way you are wrong. Ingestion deduplicates before it transforms, inside one transaction, so retries are free and a failed transform leaves no partial derived metric behind. Notifications go through an outbox with a claim step and an explicit uncertain state, because a connection that broke after the request left is not something you retry against a stranger's endpoint. It is Python, but none of those decisions are: the version predicate is the same predicate in EF Core, the tenant filter is a global query filter there and a repository function on Prisma, and I keep that mapping written down alongside the course."

## What I would do next

1. Idempotency keys on create. Updates are protected by revisions, but a create has no operation receipt, so an interrupted POST leaves the client unable to tell whether the record exists. The dedupe-key shape from ingestion is the model to reuse.
2. A lease on outbox claims. `deliver_one` already claims exactly once, but a worker that crashes between claim and outcome leaves the row in `sending` forever. A `claimed_at` column plus a reclaim timeout converts that from a manual investigation into a recoverable state.
3. Cursor pagination on the list endpoints, replacing offset with a keyset on `(organization_id, id)`, which removes the row-shifting that the current guarantee has to disclaim.
4. The extension exercise from `astraupskill/03-WORKED-CHANGE.md`: a bounded "description contains" filter on the dashboard list, applied before counting and pagination so `X-Total-Count` and the returned rows describe the same set.
