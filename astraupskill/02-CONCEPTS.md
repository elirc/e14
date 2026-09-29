# The invariants behind a CRUD application

An invariant is a rule that must remain true after every accepted operation. “The form worked when I clicked it” is an observation. “A token cannot modify another organization's dashboard” is an invariant. Mid-level engineering starts with naming these rules and deciding where to enforce them.

## Identity, tenancy and permission are different checks

E14 stores organizations and memberships separately from users. A token identifies an organization and may identify a user. Its effective permissions come from a named role plus explicit scopes. A user-backed token is also checked against the current membership; a formerly privileged token cannot continue exercising privileges removed from that membership.

Consider two users with access to dashboard IDs 12 and 19 in different organizations. A request to `/api/v1/dashboards/19` does not become authorized because the caller knows the ID. `scoped_record()` constrains the query by both ID and the organization derived from the authenticated principal. The payload cannot select its own organization. A cross-organization lookup returns 404, avoiding confirmation that the other organization's record exists.

Permissions still matter inside one organization. A logs reader may list saved log queries but cannot create them. A metrics writer cannot move a saved metric query to the logs module unless they also possess logs write permission. Updating a record's classification can itself cross an authorization boundary.

An `iam:write` scope is not permission to grant arbitrary privileges. The token and user creation services require the granted permissions to be a subset of the caller's own permissions. Organization provisioning additionally requires a signed-in organization administrator. Inspect [the access tests](../tests/test_contracts_and_auth.py) and explain which attack each condition prevents.

## Validation has several layers

The HTTP boundary bounds raw bytes, content type and JSON syntax. Request models validate domain shapes: a stream name, a finite metric value, an ordered timestamp window. Configuration validators inspect nested pipeline steps and alert conditions. Reference checks confirm that a routed stream exists and has the right type. Database constraints protect uniqueness and foreign keys even if two requests race.

For example, these requests fail for different reasons:

```json
{"name":"daily","type":"logs","retention_days":-1}
```

This is a schema error: retention cannot be negative. A second attempt to create the same stream name in one organization is a uniqueness conflict. Renaming a stream already referenced by a pipeline is a domain conflict. Treating all three as an unexplained 500 hides useful information from the learner and the user.

Unknown fields are rejected rather than silently discarded. If a client sends `retention_day` instead of `retention_days`, accepting the request while applying a default could produce a surprising retention policy. Explicit rejection makes the contract discoverable.

## Transactions define the unit of success

A transaction groups related database changes into one accepted outcome. In log ingestion, stored events, derived metrics, pipeline run history and organization-scoped retention belong to the same transaction. If a later database operation fails, earlier writes must roll back.

Pipeline failure has a separate policy. A transform works on copies and accumulates derived values locally. If one event fails transformation, that pipeline is skipped for the whole batch, its partial derived metrics are discarded, and a failed run is recorded. The original batch can still be accepted. This is a deliberate fail-open domain policy, not permission for arbitrary database failures to be swallowed.

The outer ingestion transaction still controls persistence. A recorded failed transform and accepted original logs commit together. A retention failure after those rows are staged rolls everything back. [The ingestion tests](../tests/test_ingestion_transactions.py) inject that exact failure and inspect the database afterward.

SQLite permits one writer at a time. `BEGIN IMMEDIATE` reserves the write transaction before deduplication and reference checks. This avoids two requests both deciding that the same deduplication key is absent. Unique indexes remain a second enforcement layer; application checks alone are insufficient.

## A revision protects the user's intent

A dashboard response includes `version: 3` and an ETag such as `"v3"`. To change or delete it, the client sends:

```http
PUT /api/v1/dashboards/12
Authorization: Bearer <your-token>
If-Match: "v3"
Content-Type: application/json

{"name":"Checkout health","description":"Updated runbook","layout":{},"panels":[]}
```

Missing `If-Match` produces 428. Malformed syntax produces 400. A stale revision produces 409. The database model also includes the old version in its update/delete predicate. SQLAlchemy raises a stale-data error if the expected row was changed before flush. The ORM guarantee applies to versioned instance operations, not arbitrary bulk updates; see the [SQLAlchemy versioning documentation](https://docs.sqlalchemy.org/en/20/orm/versioning.html).

The browser stores three states during conflict review: the base loaded by the editor, the user's draft, and the latest server record. If only one editor changed a field, the merge can preserve that change automatically. If both changed it differently, the user must choose. JSON fields are treated as whole fields, so two unrelated changes inside one JSON object still require review. This conservative rule is easier to explain than an undocumented deep-merge algorithm.

The remaining concepts (retries, query budgets, delivery through the outbox) are in [02b](02b-CONCEPTS-BEFORE-PRACTICE-3.md); read them before practice exercise 3.
