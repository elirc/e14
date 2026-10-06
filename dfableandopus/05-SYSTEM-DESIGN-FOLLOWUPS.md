# System design follow-ups

Each answer starts from what the code does now, then names the trade-off and the target-stack equivalent.

## The shape today

```
  browser (token in tab memory, never localStorage)
        |
        | HTTP, localhost only
        v
+-------------------------------------------------------+
| LocalHTTPBoundary  (ASGI, app/http_boundary.py:34)     |
|   duplicate sensitive header ............ 400          |
|   non-local Host / cross-site / origin .. 403          |
|   Content-Encoding != identity .......... 415          |
|   declared Content-Length > limit ....... 413          |
+-----------------------+-------------------------------+
                        |
                        v
+-------------------------------------------------------+
| FastAPI + Pydantic (extra="forbid") ..... 422          |
|   Depends(get_principal), Depends(get_db)              |
+-----------------------+-------------------------------+
                        |
                        v
+-------------------------------------------------------+
| register_resource closures  (app/crud.py:180)          |
|   BEGIN IMMEDIATE                                      |
|   scoped_record  -> 404 (foreign tenant too)           |
|   permit         -> 403                                |
|   check_revision -> 428 / 400 / 409                    |
|   validate_references, apply_values, version += 1      |
|   write_audit_log, commit, ETag "v<n>"                 |
+-----------------------+-------------------------------+
                        |
       +----------------+-----------------+
       v                                  v
+----------------+              +-------------------------+
| SQLite         |              | AlertDelivery (outbox)  |
| version_id_col |              | pending -> sending ->   |
| on every       |              |   sent | failed |       |
| versioned model|              |   uncertain             |
+----------------+              +-----------+-------------+
                                            |
                                  deliver_one, operator only,
                                  claim commits BEFORE the send
```

## 1. Multi-tenancy at scale. What holds and what does not?

What holds: the tenant predicate is in one function, `scoped_record` (`app/crud.py:88`), and the list query applies the same predicate before anything else (`app/crud.py:191-193`). A cross-tenant id is a 404, so existence is not confirmed. Dedup keys are scoped too (`app/services/deduplication.py:16`), which matters because an unscoped dedupe key is cross-tenant data loss with no permission violation to catch it.

What does not hold at scale: enforcement is per call site, so the guarantee is "nobody forgot" rather than "nobody can forget". As routes multiply, that is a code-review property, not a system property.

The target-stack answer: on EF Core, `HasQueryFilter(r => r.OrganizationId == tenant.Id)` makes it structural for reads, and the audit point becomes any use of `IgnoreQueryFilters()`. On Prisma there is no equivalent, so the repository function stays the guard and you enforce it with a lint rule or by making the raw client inaccessible outside the repository. On Postgres the strongest version is row-level security with the tenant in a session variable, which survives even a raw query.

Trade-off: RLS costs you the ability to do cross-tenant admin work through the same connection, and it makes some query plans worse because the predicate is always present.

## 2. Concurrent writers. What is already right?

Two layers, and they catch different things, which is the answer an interviewer is listening for. `check_revision` (`app/crud.py:100`) catches a client whose view of the record is old. `version_id_col` (`app/models.py:103`, `app/models.py:179`) catches a commit that landed between this request's own read and its own commit. The first is about the user, the second is about the process. `BEGIN IMMEDIATE` at `app/crud.py:258` takes the write lock before the read so that the read feeding the decision is inside the write transaction.

What breaks when you leave one process: SQLite's global write serialisation is doing quiet work here. On Postgres the version predicate still works, and you have a choice between optimistic retry and `SELECT ... FOR UPDATE`.

Trade-off: optimistic keeps throughput and pushes retry into the caller; pessimistic simplifies reasoning and introduces lock waits and deadlock ordering. For configuration records edited by humans, optimistic is clearly right, which is what this codebase chose. For a counter incremented by machines it would be wrong.

## 3. Background jobs. Turning the operator drain into a worker.

Half the design is already there. `deliver_one` (`app/services/notification_outbox.py:70`) claims with a conditional update and treats `rowcount != 1` as "someone else won", and it commits the claim and closes the session before the network call, so no lock is held across a socket.

The missing half is a lease. A worker that dies between claiming and recording an outcome leaves the row in `sending` forever, which `astraupskill/VERIFICATION.md` states outright. The fix is a `claimed_at` column and a reclaim rule: a `sending` row older than the lease returns to `pending`. And on Postgres the batch selection becomes `SELECT ... FOR UPDATE SKIP LOCKED`, which is what both target-stack equivalents use, a Node worker or an ASP.NET `BackgroundService`.

Trade-off: a lease reintroduces the duplicate-delivery risk the `uncertain` state was designed to avoid, because "the lease expired" is indistinguishable from "the worker is slow". That is why the payload carries `delivery_id` (`app/services/notification_outbox.py:85`): you make the receiver able to deduplicate, and then a lease is safe.

## 4. Pagination at a million rows.

Today: `limit` capped at 100, `offset` capped at 10,000 (`app/crud.py:186-187`), ordered by id before offset and limit (`app/crud.py:208`), with `X-Total-Count` from the same filtered query (`app/crud.py:205-206`). The offset cap is the interesting choice, because it is an admission: deep offsets are refused rather than served slowly.

At a million rows, two things break. Offset pagination makes the database walk the skipped rows, and the count query becomes the expensive half of every list request. And rows shift between pages under concurrent insertion or deletion, which the verification document already discloses.

The answer: keyset pagination on `(organization_id, id)`, which is already the ordering, with the cursor being the last id seen and the predicate `id > cursor`. That index is one you want anyway. For the count, either drop the exact total or serve an estimate.

Trade-off: keyset removes random page access, which product teams ask for and rarely need, and it makes "jump to the last page" a reverse-ordered query rather than an offset.

## 5. Authentication and session handling.

The choices here are deliberate and worth defending. The browser keeps the bearer token in tab memory, so a page reload requires login again, and `astraupskill/README.md` says why: it makes the authentication lifecycle visible while avoiding browser storage of bearer tokens. Tokens are rechecked against current access rather than trusted for their whole lifetime, which `tests/test_contracts_and_auth.py:113`, `test_token_rechecked_against_current_access`, pins. Privilege escalation through token minting is explicitly blocked: `test_ingest_token_cannot_include_admin_role` (`tests/test_contracts_and_auth.py:90`) and `test_scoped_service_cannot_mint_admin_or_user_token` (`:147`).

What is missing for production: there is no distributed rate limiter, no account recovery flow and no email transport, all listed as limits in `astraupskill/VERIFICATION.md`. The CSRF story is currently carried by the local-only boundary, which rejects cross-site fetches and mismatched origins (`app/http_boundary.py:77-81`); that stops being sufficient the moment the app is not localhost-only.

Trade-off: in-memory tokens are the most secure option and the worst experience, since every reload is a login. A refresh-token-in-httpOnly-cookie design is the usual compromise, and it drags in real CSRF defence, which is the cost.

## 6. Observability of the observability tool.

There is already an audit trail: every create, update and delete writes an audit row inside the same transaction (`app/crud.py:238-245`, `app/crud.py:269-276`), so an audit entry cannot exist for a write that rolled back. That is the expensive part of observability and it is done.

What I would add first is not generic request metrics but the domain counters that tell you which human to wake: the count of 409s, because a rising conflict rate means the UI is showing stale data rather than that users are careless; the outbox queue depth and the age of the oldest `pending` row, because a stalled outbox is silent by construction; and the count of rows in `uncertain`, which is a work queue for a person.

Trade-off: logging inside the transaction is tempting and wrong, because the log line survives a rollback. Emit from the audit rows after the commit, or accept that your logs describe attempts rather than outcomes.

## 7. The query surface at scale.

Today the budget is per query: engine limits, a progress-handler timeout producing 408 (`app/services/query_safety.py:96-99`), and an 8 MiB result cap. What it does not have is a budget per tenant or per user over time. One customer running a hundred expensive-but-legal queries a second is within every limit and still takes the service down.

The answer is a concurrency limit and a cost accounting per organization, plus moving user queries onto a separate read replica or connection pool so they cannot starve the write path. On Postgres the per-query half becomes `statement_timeout` and a read-only role with table grants, replacing the authorizer callback, which has no equivalent.

Trade-off: a separate pool costs you the ability to serve a user query against the very latest write, which for an observability product is mostly fine and occasionally surprising.

## 8. Porting the whole thing to ASP.NET Core with EF Core.

What ports directly: the status code contract, the ordering of checks inside the route, the outbox state machine, and the deduplicate-then-transform ordering. Those are protocol and domain decisions with no Python in them.

What changes: `scoped_record` becomes a global query filter and gets *stronger*, because it applies to reads you did not remember to write. `version_id_col` becomes `[ConcurrencyCheck] int Version` or `[Timestamp] byte[] RowVersion`, and you catch `DbUpdateConcurrencyException` and answer 409, an explicit mapping from ORM exception to HTTP code, exactly what `app/errors.py:29-36` already does for `StaleDataError`. `extra="forbid"` becomes `JsonSerializerOptions { UnmappedMemberHandling = Disallow }`, which is not the default, so it is a thing you must remember. And the middleware becomes real middleware, which is a straight translation.

What gets worse: the generic `register_resource` factory, which registers five resources from one closure, has no comfortable C# equivalent without generics gymnastics. The idiomatic .NET version is five controllers sharing a base class or a generic `CrudController<TEntity, TRequest>`, and it will be more code. That is a fair trade for compile-time checking, and it is worth saying that you know it is a trade rather than pretending either language wins.
