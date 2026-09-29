> Historical onboarding note: this describes the original MVP. Read the [current learning course](../../../../astraupskill/README.md) for the revised CRUD, authorization, migration and transaction behavior. Exact original text is preserved under `docs/original/`.

# `app/api.py`

## What This File Is For

This file is the main HTTP entry point for the application. It is both the app factory and the route-registration module.

In plain language:
- It creates the FastAPI app.
- It wires shared runtime state into `app.state`.
- It declares the public API surface of the product.
- It translates HTTP requests into calls to service-layer functions.

This is an entry point and coordinator, not a deep domain-logic file.

## Why This File Matters

This is one of the highest-leverage files in the repo because it answers a junior developer’s first practical questions:
- What can this system do?
- Which endpoints exist?
- What permission protects each one?
- Which service file should I read next?

Broader concepts this file teaches:
- thin route handlers
- dependency-driven auth and authorization
- app lifecycle setup
- API-to-service layering
- where an MVP starts to want route modularization

## Key Exports / Main Units

- `create_app(app_settings: Settings | None = None) -> FastAPI`
  Creates the FastAPI app, sets lifecycle behavior, stores shared state, initializes the database, and registers all routes.

- Route handlers such as `bootstrap`, `login`, `ingest_logs_route`, `logs_search`, `alerts_test`
  These are the application’s transport adapters. Each one converts validated request data into a service call and shapes the response.

## How It Works

The file starts by importing settings, DB helpers, dependency functions, models, schemas, and service functions. That import list is a useful architecture clue: the route layer depends on almost every other layer, but those other layers do not depend on the route layer.

The main control flow starts in `create_app`:

1. Resolve settings.
2. Define a FastAPI lifespan context manager.
3. During startup, build the SQLAlchemy engine and session factory.
4. Store process-local helpers in `app.state` such as:
   - `settings`
   - `engine`
   - `SessionLocal`
   - `rate_limits`
   - `retention_last_run`
5. Create tables with `init_db`.
6. Register all routes.

After that, the file is mostly a long sequence of route handlers grouped informally by concern:
- health and setup
- auth and org management
- tokens and streams
- ingestion
- query APIs
- dashboards
- alerts
- pipelines
- saved queries

Most routes follow a consistent pattern:

1. Accept a Pydantic request model.
2. Require authentication and often a permission.
3. Call one service function.
4. Return plain dictionaries or a simple response model.

Examples of the pattern:
- `ingest_logs_route` validates `LogsIngestRequest`, requires `logs:write`, then delegates to `ingest_logs`.
- `metrics_query` validates `MetricsQueryRequest`, requires `metrics:read`, then delegates to `query_metrics`.
- `alerts_test` loads an alert row, enforces org ownership, then delegates to `run_alert`.

One subtle pattern to notice is that not every route is equally thin. Some handlers still perform direct ORM work:
- listing tokens
- listing streams
- creating streams
- listing dashboards or alerts

That is common in MVP code. Simple CRUD often stays near the route layer until it becomes painful.

## How It Connects To Other Files

Inbound relationships:
- `app/main.py` imports `create_app` and exposes `app`.
- Tests in `tests/test_mvp.py` instantiate the app through `create_app(settings)`.

Outbound relationships:
- `app/deps.py` provides `get_db`, `get_principal`, `require_permission`, and `current_org`.
- `app/schemas.py` provides request and response contracts.
- `app/services/auth.py`, `ingestion.py`, `queries.py`, `alerts.py`, `pipelines.py`, and `dashboards.py` implement most major behaviors.
- `app/models.py` is used directly in places where the route performs lightweight ORM work.
- `app/services/common.py` is used for audit logging in some CRUD-style routes.

Important contracts:
- Route permissions must match the sensitivity of the operation.
- Route schemas must produce the field shapes the service layer expects.
- Route-level org checks must never bypass `principal.organization_id`.

## Important Design Choices

- Centralized route registration in one file
  Tradeoff: great discoverability early, growing coordination cost later.

- Lifespan-based app setup
  Likely chosen because it keeps setup explicit and test-friendly.

- Dependencies for auth and DB session handling
  This keeps repeated boilerplate out of each route and makes security checks more uniform.

- Mixed style between thin routes and lightweight inline CRUD
  Tradeoff: less ceremony in an MVP, but more inconsistency about where logic “should” live.

- Plain dictionaries returned from many endpoints
  Tradeoff: fast iteration and readable responses, but weaker explicit output contracts than fully modeled response schemas.

## Things A Junior Dev Should Notice

- `principal.organization_id` is the real tenant boundary. A request body does not get to decide tenant scope.
- Permissions are attached per route. Forgetting `require_permission(...)` is a high-risk mistake.
- This file tells you which service owns a behavior. When debugging, use the route to find the next file.
- The app stores mutable operational state in `app.state`. That works for one process, but not as a distributed source of truth.
- Some routes load ORM rows directly and check org ownership in-place. If you add a similar route, copy the safety behavior, not just the shape.

## Code Review Lens

If this file appears in a pull request, focus on:

- Correctness risks
  - missing or incorrect permission dependency
  - missing org ownership check after loading a row by id
  - request model mismatch with service expectations

- Edge cases
  - wrong status code for common failure modes
  - a route that allows access to cross-org resources by id
  - inconsistent treatment of missing resources

- Maintainability concerns
  - route logic becoming large enough to deserve service extraction
  - duplicate logic spreading between similar endpoints

- Missing validation
  - new endpoints using raw `dict` instead of a request model without a strong reason

- State consistency
  - route performs multiple writes but does not clearly preserve invariants

- Error handling
  - broad exceptions that flatten meaningful failure types

- Testability
  - new route lacks a path in `tests/test_mvp.py` or a similar integration-style test

## Common Change Scenarios

### 1. Add a new endpoint

Before editing:
- inspect `app/schemas.py` for the request contract
- inspect `app/deps.py` and `app/permissions.py` for the right permission
- inspect the relevant service module for where the business logic should live

### 2. Add a new field to an existing response

Before editing:
- inspect the underlying model in `app/models.py`
- check whether tests assert exact response content
- decide whether the field belongs in transport shape or should stay internal

### 3. Split routes into smaller modules

Before editing:
- inspect import coupling carefully
- preserve the existing app factory behavior
- make sure dependency and startup behavior remain centralized

### 4. Tighten auth on a route

Before editing:
- inspect neighboring routes for consistency
- inspect tests for existing behavior assumptions
- inspect service code to see whether it also assumes broader access

## Suggested Exercises

1. Trace `POST /api/v1/ingest/logs/json` from route definition to the database write path.
2. Find three routes that query by id and list how each one enforces org ownership.
3. Pick one inline CRUD route and propose whether it should stay here or move to a service.
4. Identify one route where a response model could improve clarity.

## Observed Facts vs Inference

### Observed Facts

- This file defines the FastAPI app and all HTTP routes.
- Startup stores the engine, session factory, settings, and operational state on `app.state`.
- Many routes delegate quickly to service functions.
- Some simpler CRUD operations still use ORM models directly inside the route handler.

### Inference

- The single-file route layout was likely chosen to maximize MVP readability and shipping speed.
- The codebase is approaching the point where route modules by feature area would improve maintainability.
