> Historical onboarding note: this describes the original MVP. Read the [current learning course](../../../../astraupskill/README.md) for the revised CRUD, authorization, migration and transaction behavior. Exact original text is preserved under `docs/original/`.

# `app/deps.py`

## What This File Is For

This file defines reusable FastAPI dependencies for database access, authentication, authorization, and a few principal-derived helpers.

In plain language:
- It decides how a request gets a DB session.
- It turns a bearer token into the current authenticated principal.
- It provides a reusable permission gate for routes.

This is a request-boundary helper file with strong security implications.

## Why This File Matters

A lot of serious bugs in backend systems happen because the authentication boundary is unclear. This file makes that boundary explicit.

Broader concepts this file teaches:
- request-scoped resource management
- dependency injection in FastAPI
- principal resolution
- authorization as a composable dependency rather than inline route code

## Key Exports / Main Units

- `bearer`
  The FastAPI `HTTPBearer` security helper that parses the Authorization header.

- `get_db(request: Request) -> Generator[Session, None, None]`
  Opens a database session from `app.state.SessionLocal` and closes it after the request.

- `get_principal(...) -> Principal`
  Resolves the current token, validates it, updates `last_used_at`, and returns a security principal object.

- `require_permission(module: str, action: str)`
  Returns a dependency that enforces one permission string like `logs:read`.

- `current_org(db: Session, principal: Principal) -> Organization`
  Loads the organization row for the authenticated principal.

- `membership_for_principal(...)`
  Loads membership data if the principal came from a user-backed token.

- `permission_list(principal: Principal) -> list[str]`
  Expands role and scope grants into a sorted permission list.

## How It Works

The simplest part is `get_db`:
- it reads the session factory from `request.app.state`
- creates a session
- yields it
- closes it in `finally`

That means route handlers do not need to manage DB session lifecycle manually.

The most important function is `get_principal`:

1. Read bearer credentials from the request.
2. If no credentials exist, raise `401`.
3. Hash the presented token value.
4. Query `api_tokens` for an active token with that hash.
5. Reject missing or expired tokens.
6. Update `last_used_at`.
7. Optionally load the user for email context.
8. Build and return a `Principal`.

`require_permission` is a higher-order function. It creates a dependency specialized to one permission string. That lets routes declare intent like:

`Depends(require_permission("logs", "write"))`

This pattern is valuable because the route reads like a policy statement instead of manually calling an auth helper inside the function body.

One subtle behavior: `get_principal` calls `db.commit()` after updating `last_used_at`. That means authentication itself performs a write. A reviewer should remember this when thinking about request cost and transaction behavior.

## How It Connects To Other Files

Inbound relationships:
- `app/api.py` uses these dependencies on many routes.

Outbound relationships:
- `app.models.py` provides `ApiToken`, `Organization`, `Membership`, and `User`.
- `app.permissions.py` maps roles and scopes to permission strings.
- `app.security.py` provides the `Principal` type plus token hashing and UTC time helpers.

Important contracts:
- `get_principal` assumes tokens are stored hashed at rest.
- `require_permission` assumes permission names match the strings in `app/permissions.py`.
- All callers must treat `principal.organization_id` as authoritative tenant scope.

## Important Design Choices

- Auth as a dependency rather than middleware-only behavior
  This makes per-route requirements explicit and composable.

- `Principal` as a small structured object
  Likely chosen to keep downstream code simple and decoupled from raw ORM token rows.

- Permission strings built from `module:action`
  Tradeoff: readable and flexible, but easy to drift if naming conventions are not kept consistent.

- Token activity update in the auth dependency
  Tradeoff: useful operational metadata versus an extra write on authenticated requests.

## Things A Junior Dev Should Notice

- Authentication and authorization are separate steps here.
  - `get_principal` answers “who is this?”
  - `require_permission` answers “may they do this?”

- This file does not accept org identity from the client. It derives it from the token.

- `membership_for_principal` can return `None` for non-user tokens. That is a clue that not all principals are people.

- The permission system merges role-based permissions with token scopes. If you change one side, inspect the other.

- Because token lookup is hash-based, you cannot recover the original token from the database. That is intentional.

## Code Review Lens

If this file were in a pull request, focus on:

- Correctness risks
  - missing expiration checks
  - wrong permission string composition
  - using untrusted request data instead of principal-derived org identity

- Edge cases
  - revoked token behavior
  - userless service tokens
  - expired token timezone handling

- Maintainability concerns
  - auth rules duplicated elsewhere instead of reusing these dependencies

- Missing validation
  - new permission strings not reflected in `app/permissions.py`

- Race conditions
  - repeated token activity writes
  - assumptions about token uniqueness or revocation timing

- Error handling
  - returning the wrong status code for missing versus unauthorized access

- Testability
  - security changes should be exercised by route-level tests, not only unit tests

## Common Change Scenarios

### 1. Add a new permission-protected route

Before editing:
- inspect `app/permissions.py`
- inspect nearby routes for the module/action naming pattern
- decide whether a read or write permission is actually appropriate

### 2. Add more principal context

Before editing:
- inspect `app/security.py` for the `Principal` dataclass
- inspect callers that construct or rely on the principal fields
- ask whether the new field is authoritative or merely convenient

### 3. Change token expiration or revocation behavior

Before editing:
- inspect `app/services/auth.py`
- inspect route tests that log in, revoke, or re-use tokens
- think about whether the change belongs in issuance, validation, or both

### 4. Move auth into middleware or a different abstraction

Before editing:
- inspect how many routes rely on per-route dependency composition
- preserve explicit permission declaration readability if possible

## Suggested Exercises

1. Find one route that uses only `get_principal` and one that uses `require_permission(...)`. Explain why.
2. Trace how a plaintext bearer token becomes a DB lookup key.
3. Identify where a missing permission becomes an HTTP `403`.
4. Propose one test that would catch a future auth regression.

## Observed Facts vs Inference

### Observed Facts

- This file owns request-scoped DB access and principal resolution.
- Token validation includes active-state and expiration checks.
- Authorization is implemented as reusable permission dependencies.

### Inference

- The author wanted auth rules to be visible at route declaration sites, not buried in service bodies.
- The principal abstraction is intentionally small to keep downstream code from depending on ORM details.
