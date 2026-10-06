# Concepts, part two: read before practice exercise 3

[Course index](README.md) · [Part one](02-CONCEPTS.md)

## A retry is not always a new operation

Telemetry deduplication keys identify retries within an organization. Logs and metrics use their explicit `dedupe_key`; traces use the pair `(trace_id, span_id)`. Missing log/metric keys mean each event is a new event. Equal keys do not compare payloads: the already accepted event wins. Clients must not reuse a key for a different intended measurement. All of this is `unseen_items` (`app/services/deduplication.py:9-30`): a `seen` set catches the in-batch copy, a scoped query catches the stored one, and it runs *before* `apply_pipelines`, so a retried event never produces a second derived metric (`app/services/ingestion.py:27-28`).

One consequence to keep in mind: a key only protects while its row exists. Retention deletes old rows inside the same ingest transaction (`maybe_enforce_retention`, `app/services/common.py:98-118`, called at `app/services/ingestion.py:77`), so an event whose timestamp is already older than the stream's retention is reported as `accepted` and then deleted before commit, and a retry of it is "accepted" again. Practice exercise 4 makes you reproduce that.

CRUD creation has no general idempotency receipt mechanism. If the connection fails after the server commits a create, repeating it may create another row for resources without a unique name. The browser therefore marks an uncertain mutation (`app/web/app.js:194`) and keeps Save disabled until the user reopens the record or starts a new draft. Do not confuse a failed response with a failed transaction.

## Queries need resource budgets

A result limit does not constrain all work performed by a query. Searching 50,000 rows and returning ten still scans 50,000 rows. E14 separately bounds query windows (31 days, `app/schemas.py:177-178`), scanned rows (`_scan_guard`, `app/services/queries.py:30`), materialized bytes (8 MiB, `app/services/query_safety.py:10`), output rows and SQL execution time (a progress handler, `app/services/query_safety.py:72-75` and `:87`). Filters are evaluated before the display limit so an early nonmatching row does not hide a later match.

SQL runs against a temporary database containing only the selected organization's bounded telemetry subset. An authorizer (`app/services/query_safety.py:77-84`) permits `SELECT`, reads of the one subset table and an allowlist of functions, and denies everything else; a progress handler interrupts expensive queries with 408. These controls address different risks. Learn their behavior from the [Python sqlite3 reference](https://docs.python.org/3/library/sqlite3.html#sqlite3.Connection.set_progress_handler) and the [query tests](../tests/test_query_safety.py).

## Delivery intent is not delivery confirmation

An alert evaluation records a `simulated` delivery by default. With `OBS_ALLOW_NOTIFICATIONS=1` and the host in `OBS_WEBHOOK_HOSTS`, webhook and Slack deliveries become `pending` outbox rows instead (`app/services/alerts.py:114-119`). A separate command, `python -m app.deliver --apply --delivery-id <id>`, claims one item with a conditional `UPDATE … WHERE status = 'pending'` before making a request (`app/services/notification_outbox.py:78-86`). A timeout can mean that the receiver accepted the message but the acknowledgment was lost; the result is marked `uncertain` and is not automatically retried (`app/services/notification_outbox.py:93-96`). So is a non-2xx response, because `send_https` raises `RuntimeError` for it (`:64-65`) and only `ValueError` maps to `failed`. This distinction appears in payments, email jobs, exports and webhook integrations throughout CRUD development.
