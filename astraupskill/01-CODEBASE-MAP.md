# Read the application along a request path

Do not begin by memorizing every model. Pick one user action and identify the boundary crossed at each step. Creating a saved query is a good first path: the browser collects a module, name, query text and parameters; the server validates that shape; authorization checks the selected module; the database commits the row and its audit entry; the response supplies an ID and version.

## Browser and HTTP boundary

[app/web/index.html](../app/web/index.html) supplies semantic forms, labels, navigation and status regions. [app/web/styles.css](../app/web/styles.css) contains the responsive layout. [app/web/app.js](../app/web/app.js) owns transient UI state: the selected resource, current record, base values, draft values, pagination offset, pending request flag and merge review.

Read `api()` first. It adds the in-memory bearer token and, for an existing record, the `If-Match` version. It distinguishes an HTTP rejection from a network failure. A network failure on a write means the outcome is unknown: the server might have committed before the connection broke. The UI preserves the draft and requires inspection rather than automatically replaying the mutation.

[app/http_boundary.py](../app/http_boundary.py) runs before FastAPI parses the request model. It checks local hostnames and same-origin browser requests, rejects ambiguous repeated security headers, bounds the raw body and rejects malformed JSON. Pydantic cannot protect memory from a huge request body that was already loaded, which is why the byte limit belongs here.

## Routing, schemas and authorization

[app/api.py](../app/api.py) constructs the application and owns its database lifespan. It also retains authentication, telemetry, evaluation and history routes. The static browser assets are mounted by the same application, so browser requests naturally use the same origin.

[app/crud.py](../app/crud.py) registers five explicitly enumerated resources. The `Resource` descriptor contains a model, request schema, permission module and editable fields. `register_resource()` creates the familiar list/create/get/update/delete endpoints. It binds a concrete Pydantic schema before FastAPI inspects each write endpoint; user input never chooses a Python class or executable expression.

[app/schemas.py](../app/schemas.py) describes transport contracts. Unknown properties are forbidden, query windows must be ordered and at most 31 days, timestamps must include an offset, and numeric values must be finite. [app/contracts.py](../app/contracts.py) validates nested executable configuration such as alert conditions and pipeline steps. A dictionary is not automatically trustworthy merely because it fits a JSON column.

[app/deps.py](../app/deps.py) turns a bearer token into a principal. It checks expiry, organization existence and current user membership. [app/permissions.py](../app/permissions.py) defines roles and explicit scopes. [app/services/auth.py](../app/services/auth.py) provisions organizations and users, creates tokens and revokes them. Authentication answers who the caller is; permission checks answer what that caller may do.

## Persistence and domain services

[app/models.py](../app/models.py) declares organizations, memberships, tokens, configuration, telemetry, execution history and audit records. Five configuration models have a non-null version column. [app/time_types.py](../app/time_types.py) normalizes new timestamps to UTC before SQLite storage and restores timezone information when rows are read.

[app/db.py](../app/db.py) creates engines and sessions, enables foreign keys, and distinguishes a fresh database from an existing schema requiring migration. [app/migrate.py](../app/migrate.py) performs the explicit additive migration. Read these before changing a model: adding a Python attribute does not safely migrate a user's existing database.

[app/services/ingestion.py](../app/services/ingestion.py) coordinates an ingestion transaction. [deduplication.py](../app/services/deduplication.py) detects existing and within-batch duplicates. [pipelines.py](../app/services/pipelines.py) transforms copies, validates results and records failures. [common.py](../app/services/common.py) supplies shared audit, stream, payload and retention operations.

[queries.py](../app/services/queries.py) implements searches and aggregations. [query_safety.py](../app/services/query_safety.py) provides bounded materialization and isolated SQL execution. [alerts.py](../app/services/alerts.py) evaluates conditions and records delivery intent. [notification_outbox.py](../app/services/notification_outbox.py) handles an explicitly claimed delivery; [app/deliver.py](../app/deliver.py) exposes the operator command.

## How to use this map

Draw a box for each layer, then annotate what it may trust. A schema may trust that raw JSON was bounded, but it may not trust tenant IDs supplied by a caller. A service may trust typed timestamps, but it still needs organization-scoped queries. A successful validation does not prove that a uniqueness constraint will succeed under concurrency. A recorded delivery intent does not prove that a remote receiver received the message.

Finally, open [tests/test_crud.py](../tests/test_crud.py) beside the CRUD module. Each rejected case should connect to one concrete invariant in the implementation. If you cannot make that connection, investigate whether the test checks the wrong layer or the implementation relies on an undocumented assumption.
