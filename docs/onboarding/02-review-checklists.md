> Historical onboarding note: this describes the original MVP. Read the [current learning course](../../astraupskill/README.md) for the revised CRUD, authorization, migration and transaction behavior. Exact original text is preserved under `docs/original/`.

# Review Checklists

These checklists are tailored to this repository’s style, but they should stay useful in similar backend-heavy application codebases.

The theme to keep in mind here is simple:
- most dangerous bugs are boundary bugs
- most expensive bugs are data-shape bugs
- most embarrassing bugs are tenant-isolation bugs

## Business Logic / Services

What to look for:
- Does the service own a clear business responsibility?
- Are invariants enforced in the service, not only assumed by callers?
- Does the function mix multiple concerns that should be separated?
- Are side effects explicit: DB writes, external calls, retention, audit logs, notifications?

Common failure modes:
- Service silently trusts caller-provided org ids
- Mutation happens before validation is complete
- A helper intended for one telemetry type is reused incorrectly for another
- Business rules end up split between route code and service code

Good questions to ask:
- What must be true before this function runs?
- What new state does it create or mutate?
- If this fails halfway through, what state is left behind?
- Should this behavior be transactionally grouped with something else?

Subtle bugs a junior dev might miss:
- A dedupe key check that is org-scoped but not stream-scoped, or vice versa
- A helper that mutates a passed-in dictionary and surprises later callers
- A “fail open” behavior changing into “fail closed” by accident

## API Routes / Controllers

What to look for:
- Are request models used instead of raw dictionaries where possible?
- Does the route enforce the right permission?
- Is tenant scope derived from the authenticated principal rather than from request data?
- Is the route thin, or is business logic leaking into it?

Common failure modes:
- Missing permission dependency on a new route
- Route accepts broad payloads and relies on downstream code to validate everything
- Inconsistent status codes for similar failure modes
- A route returns too much internal structure, coupling clients to implementation details

Good questions to ask:
- What should this route know that the service should not?
- Is the error handling consistent with nearby routes?
- Could two routes now drift because they duplicate the same precondition logic?

Subtle bugs a junior dev might miss:
- Adding a route with `get_principal` but forgetting `require_permission`
- Returning ORM objects directly and exposing fields the API did not intend to promise

## Database Schema and Persistence Logic

What to look for:
- Does each persisted record have the right tenant scope?
- Are uniqueness constraints aligned with product rules?
- Do indexes support the hottest queries?
- Are JSON columns used intentionally rather than as an escape hatch for unclear design?

Common failure modes:
- Forgetting an `organization_id` filter or column
- Adding a field to a model without considering query patterns
- Relying on application logic for uniqueness that the database should also enforce
- Storing timestamps inconsistently

Good questions to ask:
- What query patterns justify this schema?
- What should happen if the same request retries?
- Is this record append-only, updatable, or replaceable?

Subtle bugs a junior dev might miss:
- Unique constraint exists for trace ids plus span ids, but write code dedupes on a different rule
- SQLite timezone behavior differs from expectations in Python code

## Frontend State and UI Behavior

Observed from code:
- There is no frontend in this repository today.

Reusable checklist for similar codebases:
- Is UI state the source of truth, or is the server?
- Are optimistic assumptions clearly justified?
- Are loading, empty, error, and stale states handled?
- Does the UI respect permission-driven capabilities?

Common failure modes:
- UI assumes a field is always present because one backend path currently returns it
- Missing invalidation after a create or delete action
- Filtering or sorting logic diverges from backend semantics

Good questions to ask:
- What does the user see if the server is slow, partial, or inconsistent?
- What permission states should disable or hide this action?

Subtle bugs a junior dev might miss:
- UI uses a cached org id while auth state changed underneath it
- Client-side filtering makes a result look correct in small data sets but wrong in larger ones

## Async Code / Concurrency / Race Conditions

What to look for:
- Does the code depend on in-memory process state?
- Are repeated requests safe?
- Could two requests interleave and violate an invariant?
- Does one request’s side effect unexpectedly change another request’s behavior?

Common failure modes:
- Rate limiting stored only in-process and assumed to be globally correct
- Two concurrent token or user creations relying only on app-side checks
- Commit timing that makes partial state visible too early
- Background-like work happening inline on request threads

Good questions to ask:
- What happens if the same request is retried?
- What happens if two requests do this at once?
- Which invariants are guaranteed by the database versus by Python code?

Subtle bugs a junior dev might miss:
- A dedupe check and insert are not atomic
- A notification fires twice because dedupe state was not normalized across timezones

## Auth / Permissions / Security-Sensitive Paths

What to look for:
- Are passwords and tokens hashed before storage?
- Is the authenticated principal the only source of organization identity?
- Are permissions checked on both read and write paths where needed?
- Are security-sensitive actions audit-logged?

Common failure modes:
- Route checks “authenticated” but not “authorized”
- New service accepts `organization_id` as a parameter from untrusted input
- Token revocation does not actually block later use
- Sensitive fields leak in logs or responses

Good questions to ask:
- Could this action cross tenant boundaries?
- What is the minimum permission required?
- If a token is expired or revoked, where is that enforced?

Subtle bugs a junior dev might miss:
- Service token inherits a user-oriented role pattern that grants too much
- A helper returns a token prefix where a full token was expected, or vice versa

## Realtime or Event-Driven Code

Observed from code:
- No realtime transport or event bus is present.
- Pipelines and alerts behave like event-driven logic, but execute synchronously in-process.

What to look for in similar paths here:
- Is failure handling explicit?
- Is “at least once” behavior acceptable?
- Is event ordering assumed?
- Does the code document whether it fails open or fails closed?

Common failure modes:
- One bad transform blocks the whole ingest path unexpectedly
- Derived side effects are emitted without enough context to trace them later
- Notification delivery errors are swallowed without observability

Good questions to ask:
- If this side effect runs twice, is that acceptable?
- If it fails, do we prefer data loss or degraded enrichment?

Subtle bugs a junior dev might miss:
- A later pipeline step assumes an earlier step already normalized a field name

## Error Handling and Observability

What to look for:
- Are errors translated into useful HTTP responses?
- Are boundary failures explicit rather than hidden?
- Is audit logging present for sensitive admin actions?
- Would an operator have enough context to debug failures?

Common failure modes:
- Catch-all exception hides the real reason for failure
- Errors return different shapes across similar endpoints
- Operational events happen without audit logging
- Fail-open behavior succeeds silently without surfacing degraded quality

Good questions to ask:
- What would the caller know if this failed?
- What would the operator know?
- What would a test assert here?

Subtle bugs a junior dev might miss:
- Pipeline failures are recorded, but the ingest response may still look healthy unless you know to inspect run history

## Types, Contracts, and Validation

What to look for:
- Are request contracts expressed in Pydantic schemas?
- Are downstream services assuming fields that schemas do not guarantee?
- Are time ranges, enums, and payload sizes validated in the right layer?

Common failure modes:
- Validation happens only at the API layer, but not for internal callers
- Schemas permit overly broad dictionaries without documenting expected shapes
- Route and service disagree about field names or optionality

Good questions to ask:
- Which invariants belong in schema validation and which belong in business logic?
- If the payload is valid JSON, can it still be an invalid action?

Subtle bugs a junior dev might miss:
- `datetime` coercion works in route models but a helper later serializes raw dictionaries and hits timezone or JSON encoding edge cases

## Tests and Missing Test Coverage

What to look for:
- Does the change affect tenant boundaries?
- Does it change dedupe, retention, or query-limit behavior?
- Does it alter how one feature reuses another service?
- Are tests exercising only happy paths?

Common failure modes:
- Adding a feature without a regression test for permissions
- Testing only one organization in a multi-tenant system
- Forgetting retry or duplicate-submission scenarios
- Missing tests for failure safety in side-effect-heavy flows

Good questions to ask:
- Which invariant became more fragile because of this change?
- What is the smallest test that would catch a future regression?
- Should this be a route-level test, a service-level test, or both?

Subtle bugs a junior dev might miss:
- A change to query filtering can still pass existing tests if the test data set is too small to expose limit-ordering issues

## Review Priorities for This Codebase

If review time is short, focus in this order:

1. Tenant isolation and permission checks
2. Data integrity and persistence behavior
3. Query guardrails and correctness under limits
4. Side effects: pipelines, alerts, notifications, retention
5. API contract clarity and validation quality
6. Test coverage for the changed invariant

## Observed Facts vs Inference

### Observed from code

- The codebase already has tests for several high-risk behaviors.
- Auth, permissions, and org scoping are central patterns.
- Some features trade completeness for simplicity, especially around in-memory guards and query implementation.

### Inference / likely intent

- Review culture here should reward careful boundary thinking more than clever abstraction.
- The most valuable reviewers will notice missing invariants and edge cases before they notice style issues.
