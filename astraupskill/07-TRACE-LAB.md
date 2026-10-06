# Trace lab: one request becomes a log, a metric and an explanation

This lab connects the configuration CRUD workflow to the telemetry it controls. Use a fresh learning organization. The browser's Telemetry explorer provides current timestamps and sample envelopes; update the examples below to the time of your session. Requests with naive timestamps or windows longer than 31 days are rejected.

## 0. Two predict-then-run experiments (do these first)

**First session.** Create a dashboard named “Checkout health”. Add a description and save it. Open the same dashboard in a second tab, edit both copies, and observe the rejected stale edit. Explain why a successful GET does not guarantee that a later PUT can safely overwrite the record. Then find both guards: the request revision check (`check_revision`, `app/crud.py:100-113`) and SQLAlchemy's version predicate (`version_id_col`, `app/models.py:178-179`).

**Second session.** Ingest a log with a deduplication key twice. Add a `logs_to_metric` pipeline and repeat the experiment. Your expected outcome is one stored log and one derived metric, not a second metric produced by a retried request. Explain why deduplication must occur before transformation (`app/services/ingestion.py:27-28`) and why the pipeline run belongs in the same transaction.

Write your prediction before each run; the lab below assumes you have seen both outcomes.

## 1. Create a pipeline through the browser

Open Pipelines and create “Request duration”. Choose source type `logs`, leave schedule blank and use:

```json
{
  "steps": [
    {"type":"enrich","fields":{"environment":"learning"}},
    {"type":"redact","fields":["customer_email"]},
    {"type":"logs_to_metric","metric_name":"request_duration","field":"elapsed","unit":"ms","labels":{"service":"checkout"}}
  ]
}
```

The contract validator checks the step names and fields before the pipeline is stored. On ingestion, the service enriches a copy of the event, redacts the selected attribute and produces a metric only if the source attribute can be converted to a finite number. Trace the path through [contracts.py](../app/contracts.py) and [pipelines.py](../app/services/pipelines.py).

## 2. Ingest a measured request

Select “Ingest logs” in the explorer. Keep its generated current timestamp and replace the event fields with:

```json
{
  "stream":"logs-default",
  "events":[{
    "timestamp":"2026-09-12T12:00:00Z",
    "message":"Checkout request completed",
    "service":"checkout",
    "trace_id":"checkout-trace-1",
    "span_id":"root",
    "dedupe_key":"checkout-request-1",
    "attributes":{"elapsed":42,"customer_email":"example@example.com"}
  }]
}
```

The timestamp above is an illustration; use your session's current timestamp. It matters more than it looks: an event older than the stream's retention (14 days for `logs-default`) is counted as accepted and then deleted by retention in the same transaction, so you would see a success response and an empty search. The request goes to `POST /api/v1/ingest/logs/json` (`app/api.py:298-308`). A successful first request returns `{"accepted": 1, "skipped": 0, "derived_metrics": 1}`. Repeat the exact request with the same key. The duplicate is skipped before transformation: `{"accepted": 0, "skipped": 1, "derived_metrics": 0}`. The key is scoped to the organization, not the stream. Reusing it for a different intended event would suppress that event.

Search logs over the corresponding time window. The result should contain the enriched environment and the redacted email value. Query `request_duration` with aggregate `avg` and a 60-second step. Explain why the event's timestamp, the ingestion time and the metric bucket timestamp are distinct concepts.

## 3. Make the transformation fail deliberately

Create a new event with a new deduplication key and set `elapsed` to `"unknown"`. The response is `{"accepted": 1, "skipped": 0, "derived_metrics": 0}`: `float("unknown")` raises `ValueError` inside `_apply_steps` (`app/services/pipelines.py:75`), the pipeline is skipped for the batch under the fail-open policy (`:134-139`), and the original log is stored without enrichment or redaction from that pipeline. Notice that last consequence: a failed pipeline also skips its `redact` step, so `customer_email` would be stored in clear text if you had included it. Fail-open is a policy with a privacy cost.

Use the API reference to read `/api/v1/pipelines/{id}/runs`. Histories are paginated with bounded `limit` and `offset` parameters. Compare a successful run (`stats: {input, output, dropped}`) with a failed one (`stats: {input, output, failed_open: true}`). The error message is a fixed string (`app/services/pipelines.py:136-138`), so the raw event's values never reach history.

Now imagine a batch where the first event converts successfully and the second fails. The whole pipeline is skipped for that batch, and the first event's partial derived metric is discarded. This is tested in [test_ingestion_transactions.py](../tests/test_ingestion_transactions.py). Explain why retaining that partial metric would make a later retry difficult to reason about.

## 4. Connect logs to a trace

Ingest a trace with ID `checkout-trace-1`, a root span named `root`, and a child span representing a database query. Give the child `parent_span_id: "root"`. Use distinct span IDs within the trace and ordered, timezone-aware start/end timestamps.

Read `/api/v1/traces/checkout-trace-1` through the API reference. The response includes a span tree, a timeline, service edges and correlated logs. Correlation uses the exact trace ID. A log from another trace that happens to use the span ID `root` must remain excluded. If the token lacks logs read permission, correlated logs are omitted and the response says so in `correlated_logs_authorized: false` (`app/services/queries.py:457`).

Create an out-of-order child before its parent in a separate experiment. An absent parent is allowed so asynchronously arriving spans can still be represented as an orphan root. A cycle is different: A pointing to B and B pointing to A is rejected with 422, including when the second edge arrives in a later request, because `validate_trace_graph` merges stored and incoming edges before walking them (`app/services/deduplication.py:33-62`). Traces are limited to 1,000 spans and depth 64.

Trace search describes spans matching the request's filters and time window. Its span counts and durations are scoped to that matching subset; they are not a claim about every span ever stored under the trace ID. Use the detail endpoint when you need the bounded full trace.

## 5. Evaluate an alert without sending anything

Create a logs alert over your session's fixed time window with `threshold: 0` and `operator: "gt"`. Use a local notification entry such as `{"type":"local","target":"workshop"}`. Call `/api/v1/alerts/{id}/test`. The log count uses all matches in the bounded scan, not merely the displayed result limit. Repeating the same triggered evaluation inside its deduplication window (300 seconds by default) reports `"deduped": true`. Ingest one more log and evaluate again: it fires, because the count changed and the count is part of the fingerprint (`app/services/alerts.py:95-97`; practice exercise 9).

By default, all notification channels are simulated. Enabling `OBS_ALLOW_NOTIFICATIONS=1` and an explicit hostname allowlist creates pending webhook outbox records; it still does not send from the HTTP evaluation request. The separate `python -m app.deliver --apply --delivery-id <id>` command is an actual external side effect and is unnecessary for this lab. The automated tests never invoke a live provider.

## 6. Explain the complete result

Write a short account of one successful request and one failed transform. Include the organization, authenticated permission, stream, schema, deduplication decision, pipeline outcome, committed telemetry, query budget and alert result. Keep tokens and private event values out of the write-up. This exercise turns a collection of endpoints into a system you can reason about, which is the skill you will reuse when developing mid-level CRUD applications.
