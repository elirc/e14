# Concepts, part two: read before practice exercise 3

[Course index](README.md) · [Part one](02-CONCEPTS.md)

## A retry is not always a new operation

Telemetry deduplication keys identify retries within an organization. Logs and metrics use their explicit `dedupe_key`; traces use the pair `(trace_id, span_id)`. Missing log/metric keys mean each event is a new event. Equal keys do not compare payloads: the already accepted event wins. Clients must not reuse a key for a different intended measurement.

CRUD creation has no general idempotency receipt mechanism. If the connection fails after the server commits a create, repeating it may create another row for resources without a unique name. The browser therefore marks an uncertain mutation and asks the user to inspect current state. Do not confuse a failed response with a failed transaction.

## Queries need resource budgets

A result limit does not constrain all work performed by a query. Searching 50,000 rows and returning ten still scans 50,000 rows. E14 separately bounds query windows, scanned rows, materialized bytes, output rows and SQL execution time. Filters are evaluated before the display limit so an early nonmatching row does not hide a later match.

SQL runs against a temporary database containing only the selected organization's bounded telemetry subset. An authorizer permits a documented read-only subset; a progress handler interrupts expensive queries. These controls address different risks. Learn their behavior from the [Python sqlite3 reference](https://docs.python.org/3/library/sqlite3.html#sqlite3.Connection.set_progress_handler) and the [query tests](../tests/test_query_safety.py).

## Delivery intent is not delivery confirmation

An alert evaluation records a simulated delivery by default. With explicit operator configuration, webhook deliveries become pending outbox items. A separate command claims one item before making a request. A timeout can mean that the receiver accepted the message but the acknowledgment was lost; the result is marked uncertain and is not automatically retried. This distinction appears in payments, email jobs, exports and webhook integrations throughout CRUD development.
