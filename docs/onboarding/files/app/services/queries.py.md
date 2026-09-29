> Historical onboarding note: this describes the original MVP. Read the [current learning course](../../../../../astraupskill/README.md) for the revised CRUD, authorization, migration and transaction behavior. Exact original text is preserved under `docs/original/`.

# `app/services/queries.py`

## What This File Is For

This file implements the main read-side logic for logs, metrics, and traces.

In plain language:
- It runs search-style queries over stored telemetry.
- It enforces query guardrails.
- It shapes results into forms that the API returns directly.
- It also supports a small SQL surface and a small PromQL-like surface.

This is a core domain service file and one of the main complexity hotspots in the repo.

## Why This File Matters

This file teaches the hardest kind of engineering judgment in the codebase: balancing flexibility, safety, and simplicity.

Broader concepts this file teaches:
- bounded querying
- layered filtering
- shaping raw rows into observability-specific views
- safe-ish ad hoc querying
- differences between “what works” and “what scales”

## Key Exports / Main Units

- `search_logs(...)`
  Searches log events by org, time range, optional stream, free text, and field filters.

- `execute_log_sql(...)`
  Runs a bounded `SELECT` query against an org-scoped in-memory SQLite subset of logs.

- `execute_metric_sql(...)`
  Same pattern for metric data.

- `query_metrics(...)`
  Performs time-bucketed metric aggregation with optional grouping.

- `query_metrics_promql(...)`
  Parses a small PromQL-like syntax and delegates to `query_metrics`.

- `search_traces(...)`
  Finds traces by service, operation, status, duration, time range, and attributes.

- `trace_detail(...)`
  Builds a trace-detail response including a span tree, timeline, service map, and correlated logs.

- `_scan_guard(...)`, `_build_sqlite_subset_log(...)`, `_build_sqlite_subset_metrics(...)`, `_build_trace_tree(...)`
  Internal helpers for bounded execution and response shaping.

## How It Works

The file begins with two important guardrail helpers:
- `SQL_BLOCKLIST` rejects obviously unsafe SQL statements and semicolons.
- `PROMQL_RE` parses a deliberately limited PromQL-like query shape.

### Log search

`search_logs` does this:
1. Validate the time range.
2. Build a SQLAlchemy query scoped to the principal’s organization and time window.
3. Optionally filter by stream in SQLAlchemy.
4. Count rows and apply `_scan_guard`.
5. Load rows ordered by time descending.
6. Apply text and field filters in Python.
7. Build:
   - `results`
   - a minute-bucket histogram
   - a discovered field list

This is a place to read carefully. Some filtering happens in the database, but some happens after rows load into Python.

### SQL over logs and metrics

The SQL path is intentionally constrained:
1. Validate time range.
2. Reject non-`SELECT` queries and blocked keywords.
3. Load an org-scoped subset of rows from the real database.
4. Copy those rows into an in-memory SQLite database.
5. Run the user query there.
6. Return only bounded results.

This is clever for an MVP because it avoids exposing raw DB access across tenants, but it is also limited:
- the table shape is simplified
- JSON fields are serialized as strings
- performance depends on copying a subset into memory

### Metric queries

`query_metrics`:
1. Validate the time range.
2. Filter metric rows by org, time, and metric name.
3. Count rows and apply `_scan_guard`.
4. Apply label filters in Python.
5. Bucket rows into fixed time steps.
6. Aggregate values by requested function and group-by labels.

`query_metrics_promql` is basically a parsing adapter that translates limited syntax into a `MetricsQueryRequest`.

### Trace search and trace detail

`search_traces`:
1. Validate time range.
2. Filter by org and optional trace search fields.
3. Count rows and apply `_scan_guard`.
4. Apply attribute filters in Python.
5. Group spans by `trace_id`.
6. Produce summary rows including root service, root operation, duration, and status.

`trace_detail`:
1. Load all spans for one trace in org scope.
2. Load correlated logs by `trace_id` or `span_id`.
3. Build a span tree.
4. Build a flat timeline.
5. Build a service map by parent-child service transitions.

This function is a good example of observability-specific read modeling: it is not just “fetch rows,” it is “assemble a debug view.”

## How It Connects To Other Files

Inbound relationships:
- `app/api.py` routes for logs, metrics, traces, SQL queries, PromQL-like queries, and alert evaluation.
- `app/services/alerts.py` reuses these query functions to evaluate rules.

Outbound relationships:
- `app.models.py` provides the telemetry tables.
- `app.schemas.py` provides request model types for internal construction and reuse.
- `app.services/common.py` provides time-range validation and stream lookup.

Important contracts:
- Callers must pass an authenticated `Principal`.
- Time ranges are mandatory for the heavy query paths here.
- SQL requests are intentionally not full SQL against the production database.

## Important Design Choices

- Query guardrails as first-class behavior
  This is not an optional optimization. It is part of the API’s safety contract.

- Filtering partly in SQLAlchemy and partly in Python
  Tradeoff: simpler implementation for dynamic JSON-style fields, but potential correctness and performance surprises.

- In-memory SQLite subset for ad hoc SQL
  Tradeoff: strong tenant isolation and low implementation complexity versus limited fidelity and scalability.

- Fixed-step bucket aggregation for metrics
  Simple and predictable, but not yet a full time-series engine.

- Trace-detail view assembled in code
  Likely chosen because the consumer wants a higher-level structure than the database stores directly.

## Things A Junior Dev Should Notice

- This file is where “works for the MVP” is most visible.
- `_scan_guard` protects the system from expensive queries, but it does not guarantee every query is optimally accurate or efficient.
- Some filters happen after `.limit(...)` and after row loading. That means result semantics are not the same as “fully filtered query, then limited query.” A reviewer should notice that.
- The SQL interface is safer than exposing raw DB access, but it is not a full SQL engine.
- `trace_detail` correlates logs by both `trace_id` and `span_id`, which is a practical observability UX choice.

Easy bug territory:
- changing filter order and accidentally altering returned results
- widening the SQL surface without revisiting tenant safety
- changing trace tree logic and breaking non-rooted or partially missing parent relationships

## Code Review Lens

If this file were in a pull request, focus on:

- Correctness risks
  - missing org scope
  - filter order changing semantics
  - duration or bucket calculations using wrong units or timezones

- Edge cases
  - empty result sets
  - malformed PromQL-like label syntax
  - traces with missing parents
  - large result windows near scan caps

- Maintainability concerns
  - new query features bolted on without clarifying whether they belong in SQLAlchemy, Python, or a dedicated engine

- Missing validation
  - SQL parser or blocklist widened without strong tests

- Race conditions
  - less about concurrency here, more about stale assumptions from recent writes or partial ingestion

- Error handling
  - whether invalid query requests become clear `400`s instead of server errors

- Testability
  - new query behavior should have tests that prove both happy path and guardrail behavior

## Common Change Scenarios

### 1. Add a new searchable field

Before editing:
- inspect the underlying model in `app/models.py`
- inspect ingestion code to ensure the field is written consistently
- decide whether filtering can happen in SQLAlchemy or only in Python

### 2. Expand the SQL surface

Before editing:
- inspect the in-memory table builders
- inspect the blocklist and threat model
- decide whether the new feature still preserves tenant isolation

### 3. Change metric aggregation semantics

Before editing:
- inspect API contracts in `app/schemas.py`
- inspect alert evaluation in `app/services/alerts.py`
- inspect tests that rely on current aggregation behavior

### 4. Improve trace detail output

Before editing:
- inspect how trace search and trace detail differ
- inspect tests around trace/log correlation
- decide whether the output is transport shape, domain logic, or both

## Suggested Exercises

1. Find one place where filtering happens in Python after rows are loaded and explain the tradeoff.
2. Trace how a SQL query is kept tenant-scoped even though the user supplies the SQL string.
3. Explain how `trace_detail` builds the service map.
4. Propose one regression test for a query-limit edge case.

## Observed Facts vs Inference

### Observed Facts

- The file implements logs search, metric aggregation, trace search/detail, bounded SQL, and a small PromQL-like adapter.
- Query guardrails are enforced with row and scan caps.
- Some filtering logic occurs after rows are already loaded into Python.

### Inference

- This file is intentionally pragmatic rather than engine-perfect.
- The current design favors explicit safety rails and understandable code over building a sophisticated dedicated query engine too early.
