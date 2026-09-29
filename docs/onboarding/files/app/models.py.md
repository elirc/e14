> Historical onboarding note: this describes the original MVP. Read the [current learning course](../../../../astraupskill/README.md) for the revised CRUD, authorization, migration and transaction behavior. Exact original text is preserved under `docs/original/`.

# `app/models.py`

## What This File Is For

This file defines the persistent data model of the application using SQLAlchemy ORM classes.

In plain language:
- It tells you what the system stores.
- It tells you which records belong to organizations.
- It encodes some important invariants with indexes and uniqueness constraints.

This is the core domain-and-persistence file.

## Why This File Matters

If you understand this file, many other files become easier to reason about. The services and routes are mostly manipulating concepts introduced here.

Broader concepts this file teaches:
- multi-tenant data modeling
- structured columns plus JSON flexibility
- product boundaries expressed as tables
- where to put invariants in schema design instead of only in application code

## Key Exports / Main Units

- `Base`
  SQLAlchemy declarative base for all ORM models.

- `StreamType`, `TokenType`
  Enums that keep key categories constrained.

- `Organization`, `User`, `Membership`, `ApiToken`
  Identity and access-control models.

- `Stream`
  The first-class container for telemetry ingestion and retention settings.

- `LogEvent`, `MetricPoint`, `TraceSpan`
  The core telemetry record types.

- `Dashboard`, `DashboardPanel`, `SavedQuery`
  Models for query and visualization workflows.

- `AlertRule`, `AlertDelivery`
  Models for alert configuration and execution history.

- `Pipeline`, `PipelineRun`
  Models for transform definitions and run tracking.

- `AuditLog`
  Model for recording security- and admin-relevant actions.

## How It Works

The file begins with a shared `utcnow()` helper and the declarative `Base`. After that, models are grouped roughly by responsibility rather than by strict dependency order.

The identity side of the model:
- `Organization` is the tenant root.
- `User` represents a person-like identity.
- `Membership` links a user to an organization with a role.
- `ApiToken` represents bearer credentials and can optionally belong to a user.

The telemetry side of the model:
- `Stream` belongs to an organization and has a type, retention, and ingestion settings.
- `LogEvent` stores log rows with flexible `attributes`.
- `MetricPoint` stores time-series points with flexible `labels`.
- `TraceSpan` stores spans with trace relationships and timing fields.

The product-workflow side:
- dashboards and panels
- saved queries
- alerts and deliveries
- pipelines and pipeline runs
- audit logs

Several design patterns repeat:

- `organization_id` appears on most top-level records.
- JSON columns allow some schema flexibility without creating a new table for every possible field.
- targeted indexes support likely query patterns:
  - logs by org and time
  - logs by org and trace id
  - metrics by org and time
  - traces by org and start time
  - traces by org and trace id
- uniqueness constraints encode important identity rules:
  - one membership per user-org pair
  - one stream name per org
  - one dashboard name per org
  - one pipeline name per org
  - one span id per trace within an org

One especially important pattern is that telemetry tables are not symmetric in every detail:
- logs emphasize text plus flexible attributes
- metrics emphasize numeric values plus labels
- traces emphasize hierarchical relationships and durations

That difference explains why the query and ingestion code is split by telemetry type instead of forcing one generic abstraction everywhere.

## How It Connects To Other Files

Inbound relationships:
- `app/db.py` uses `Base.metadata.create_all(...)`.
- Route handlers and services import these classes for reads and writes.
- `app/security.py` creates `ApiToken` instances.
- `tests/test_mvp.py` indirectly exercises many of these models through API calls.

Outbound relationships:
- No application-specific outbound dependencies. This file is near the bottom of the dependency graph.

Important contracts:
- Services rely on `organization_id` existing for tenant scoping.
- Query code relies on the named indexes and time fields to support search semantics.
- Ingestion code assumes the JSON fields can safely hold flexible payload data.

## Important Design Choices

- One schema file for many product areas
  Tradeoff: easy discovery for a small codebase, harder long-term ownership separation.

- JSON fields for `attributes`, `labels`, `condition`, `definition`, and similar fields
  Tradeoff: flexible MVP behavior versus weaker database-level validation and query power.

- Streams as a table instead of free-form strings on telemetry
  This supports product features like retention, payload limits, and typing.

- Separate telemetry tables instead of a single generic event table
  Likely chosen because logs, metrics, and traces have genuinely different access patterns.

- Audit and execution-history tables
  This suggests the codebase values operational traceability, not only user-facing behavior.

## Things A Junior Dev Should Notice

- “Org-scoped” is not a comment-level idea here. It is structurally present in the schema.
- `TraceSpan` is one of the richest tables because traces need parent-child relationships, timing, and searchable attributes.
- The `Dashboard.panels` relationship uses cascade delete. Deleting a dashboard deletes its panels.
- `ApiToken` stores only hashed token values, not plaintext tokens.
- JSON defaults use `default=dict` or `default=list`, which is the right pattern in SQLAlchemy, not a Python mutable default bug.

Places where bugs are easy to introduce:
- adding a new model without `organization_id` when it should be tenant-scoped
- adding a new query path without an index-aware mental model
- introducing uniqueness rules in Python without backing them with schema constraints

## Code Review Lens

If this file were in a pull request, focus on:

- Correctness risks
  - missing tenant scope on a new model
  - wrong uniqueness constraint for the business rule
  - timestamps without timezone intent

- Edge cases
  - retry behavior and dedupe expectations
  - nullable fields that are required by downstream logic

- Maintainability concerns
  - JSON columns used where structure is actually stable and important
  - too many unrelated concepts being coupled in one table

- Missing validation
  - model shape implies invariants that services do not yet enforce

- State consistency
  - delete cascades and foreign-key relationships

- Error handling
  - service code will often surface DB integrity errors if schema constraints get stricter

- Testability
  - any schema change with behavior impact should motivate a route-level or service-level regression test

## Common Change Scenarios

### 1. Add a field to a telemetry model

Before editing:
- inspect ingestion code to see where the field should be populated
- inspect query code to see whether it should be searchable
- inspect tests for any expected response shapes

### 2. Add a new product entity

Before editing:
- decide whether it is org-scoped
- decide whether it needs audit history or execution history
- inspect route and service patterns in nearby features

### 3. Tighten uniqueness or indexing

Before editing:
- inspect all write paths for retry behavior
- inspect tests that create similar records
- think about existing data migration needs, even if migrations are not implemented yet

### 4. Normalize a JSON field into structured columns

Before editing:
- inspect all readers and writers of that JSON blob
- list which keys are truly stable enough to deserve first-class columns

## Suggested Exercises

1. List every model that should never be read without org scoping.
2. Compare `LogEvent`, `MetricPoint`, and `TraceSpan` and explain why each one needs a different query strategy.
3. Identify one uniqueness constraint and write a test idea that would prove it matters.
4. Pick one JSON field and argue whether it should stay flexible or become more structured.

## Observed Facts vs Inference

### Observed Facts

- The file defines the entire current ORM schema.
- Streams, telemetry, dashboards, alerts, pipelines, and audit logs are all first-class persisted concepts.
- Many important tables are indexed by `organization_id` and time.

### Inference

- The schema is intentionally product-oriented rather than “perfectly normalized.”
- The codebase values shipping a useful observability surface quickly while still preserving a few core invariants at the schema level.
