> Historical onboarding note: this describes the original MVP. Read the [current learning course](../../../../../astraupskill/README.md) for the revised CRUD, authorization, migration and transaction behavior. Exact original text is preserved under `docs/original/`.

# `app/services/ingestion.py`

## What This File Is For

This file implements the write-side telemetry flows for logs, metrics, and traces.

In plain language:
- It receives already-authenticated, already-validated telemetry payloads.
- It applies operational guards.
- It optionally runs pipelines.
- It writes telemetry into the right tables.

This is a core domain service file for ingest behavior.

## Why This File Matters

In observability systems, ingestion is one of the most important execution paths. If it is wrong, everything downstream is wrong.

Broader concepts this file teaches:
- write-path orchestration
- guardrails before persistence
- type-specific storage logic
- transformation pipelines
- retry and dedupe behavior

## Key Exports / Main Units

- `ingest_logs(...)`
  Handles log ingestion, including pipeline transforms and optional derived metrics.

- `ingest_metrics(...)`
  Handles metric point ingestion.

- `ingest_traces(...)`
  Handles trace span ingestion and duration calculation.

## How It Works

All three functions follow the same high-level shape:

1. Resolve the target stream and enforce the expected stream type.
2. Apply rate limiting.
3. Enforce payload-size limits.
4. Run enabled pipelines for the source type.
5. Deduplicate where applicable.
6. Insert rows.
7. Commit.
8. Opportunistically enforce retention.

That repeated structure is a good signal: the file is expressing one shared ingest pattern with telemetry-type-specific details.

### `ingest_logs`

Important behavior:
- looks up the requested logs stream
- runs log pipelines, which may:
  - mutate attributes
  - filter out events
  - reroute to a different stream
  - emit derived metrics
- skips duplicate events if an org-scoped `dedupe_key` already exists
- inserts `LogEvent` rows
- inserts any derived metrics into `metrics-default`

One subtle detail: rerouting happens per event via a `_stream_name` field that pipelines may inject into the in-memory item dictionary.

### `ingest_metrics`

Important behavior:
- similar structure to logs
- dedupe is based on org-scoped metric `dedupe_key`
- writes to `MetricPoint`

### `ingest_traces`

Important behavior:
- dedupe is based on existing `(org, trace_id, span_id)` combinations
- duration is calculated from `end_ts - start_ts`
- negative durations are clamped to `0.0`

This clamping is a small but thoughtful robustness choice. It prevents bad upstream timestamps from producing nonsensical negative durations.

## How It Connects To Other Files

Inbound relationships:
- `app/api.py` calls these functions from ingestion and OTLP-like routes.

Outbound relationships:
- `app/services/common.py` provides stream lookup, rate limiting, retention, and payload-size checks.
- `app/services/pipelines.py` provides transformation and derived-data behavior.
- `app.models.py` provides the telemetry ORM classes.

Important contracts:
- The route layer must have already turned JSON timestamps into Python `datetime` objects.
- The `Principal` provides authoritative org scope.
- Pipelines may add `_stream_name` or derived metrics in agreed shapes.

## Important Design Choices

- Separate functions per telemetry type
  Tradeoff: some duplicated structure, but much clearer type-specific rules.

- Shared guards from `common.py`
  Keeps policy-like concerns reusable and consistent.

- Pipeline execution before persistence
  This allows redaction, routing, and derivation to affect stored results.

- Retention enforcement after writes
  Tradeoff: simple to implement, but not the most efficient background strategy.

- Fail-open pipeline behavior inherited from `pipelines.py`
  Likely chosen because dropping observability data due to a transform bug is worse than storing less-enriched data.

## Things A Junior Dev Should Notice

- This file assumes request schemas already normalized the payload shape. It is not a raw-JSON parser.
- Dedupe is application-level logic here, not a fully atomic DB guarantee.
- Logs are the only ingest path that can currently create derived metrics during ingestion.
- Rate limiting and retention depend on app-process memory and timing, not durable shared infrastructure.
- Stream resolution happens again if a pipeline reroutes an item. That means pipeline authors can change storage destination dynamically.

Easy bug territory:
- forgetting to keep org scope on dedupe checks
- changing derived metric shape without updating pipeline behavior
- adding a new ingest feature to one telemetry type but forgetting the others

## Code Review Lens

If this file were in a pull request, focus on:

- Correctness risks
  - wrong stream type accepted
  - dedupe keyed too broadly or too narrowly
  - writes occurring under the wrong organization

- Edge cases
  - empty payloads
  - very large payloads
  - retry behavior
  - out-of-order or bad timestamps

- Maintainability concerns
  - duplicated logic that should be extracted versus abstraction that hides important differences

- Missing validation
  - assuming pipeline output shape without guarding it

- Race conditions
  - dedupe check followed by insert is not atomic under concurrent writes

- Error handling
  - whether failures should reject the request, skip one item, or fail open

- Testability
  - changes here deserve end-to-end route tests because multiple layers interact

## Common Change Scenarios

### 1. Add a new field to ingested logs, metrics, or traces

Before editing:
- inspect `app/schemas.py`
- inspect `app/models.py`
- inspect `app/services/queries.py` if the field should become searchable

### 2. Change dedupe behavior

Before editing:
- inspect telemetry-specific uniqueness assumptions in `app/models.py`
- inspect retry-related tests in `tests/test_mvp.py`
- think about whether the rule should be app-level, DB-level, or both

### 3. Add a new pipeline side effect

Before editing:
- inspect `app/services/pipelines.py`
- inspect whether the side effect should happen before or after the main write
- inspect whether tests need to cover failure safety

### 4. Move retention out of request time

Before editing:
- inspect `app/services/common.py`
- list all places that currently rely on `maybe_enforce_retention`
- think about what operational behavior would change if retention became background-only

## Suggested Exercises

1. Trace how a single log event can become both a `LogEvent` row and a derived `MetricPoint`.
2. Explain why traces compute `duration_ms` at ingest time instead of query time.
3. Find where a pipeline can reroute data to a different stream.
4. Propose one test for duplicate ingestion retries.

## Observed Facts vs Inference

### Observed Facts

- All ingest functions enforce stream lookup, rate limiting, payload-size limits, pipeline application, and retention.
- Log ingestion can emit derived metrics.
- Trace ingestion clamps negative durations to zero.

### Inference

- The structure aims to keep ingestion predictable and easy to extend by telemetry type.
- The current implementation prioritizes understandable control flow over maximum throughput or concurrency safety.
