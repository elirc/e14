# 08. Translation: each enforced invariant on JS/TS and C#/.NET

[Course index](README.md)

Read this after chapter 03. Every invariant this Python service enforces has a named equivalent on the stacks you are training for; the table is the contract, the paragraphs after it are the differences that bite.

| invariant here | where | Express + Prisma (TypeScript) | ASP.NET Core + EF Core (C#) |
|---|---|---|---|
| a record is reachable only inside the caller's organization | `scoped_record()` (`app/crud.py:88`) | every query carries `where: { id, organizationId }`; put it in one repository function so no route can forget it | an EF Core global query filter `HasQueryFilter(r => r.OrganizationId == tenant.Id)` plus the same predicate on writes |
| unknown request fields are refused | `model_config = ConfigDict(extra="forbid")` on `RequestModel` (`app/schemas.py:64-65`) | Zod `.strict()` at the route; the service receives the parsed type | explicit DTO classes; `JsonSerializerOptions { UnmappedMemberHandling = Disallow }` if you want the same strictness |
| a stale edit cannot overwrite a newer one | `version_id_col` (`app/models.py:103`, `:179`) | `updateMany({ where: { id, organizationId, version }, data: { ..., version: { increment: 1 } } })` and treat `count: 0` as 409 | `[ConcurrencyCheck] int Version` or `[Timestamp] byte[] RowVersion`; catch `DbUpdateConcurrencyException` and answer 409 |
| the client must say which version it saw | `check_revision` (`app/crud.py:100-113`): absent 428, malformed 400, stale 409 | the identical headers: a middleware answers 428 when `if-match` is absent and passes the version down | `[FromHeader(Name = "If-Match")]` on the action; `Results.StatusCode(428)` when null |
| side effects are recorded with the change and delivered later | `AlertDelivery` rows written by `dispatch_notifications` (`app/services/alerts.py:94-132`), drained one at a time by `deliver_one` (`app/services/notification_outbox.py:70-106`) | the same table, written on the transaction client; a worker with `SELECT ... FOR UPDATE SKIP LOCKED` | the same table; a `BackgroundService` polling with `FOR UPDATE SKIP LOCKED` (`FromSqlRaw`) |
| deduplication happens before transformation, in one transaction | `ingest_logs` (`app/services/ingestion.py:21-78`): `BEGIN IMMEDIATE`, `unseen_items`, `apply_pipelines`, inserts, commit | one `$transaction` that checks the dedupe key, inserts the log, runs the transformation, writes the metric | one `DbContext` transaction doing the same four steps |
| queries have resource budgets | `execute_subset` (`app/services/query_safety.py:58-105`) plus `_scan_guard` (`app/services/queries.py:30-35`) | `statement_timeout` set per session plus a row cap on `take` | `CommandTimeout` on the context plus `Take()` |

## Where the stacks differ

- **Query filters are global in EF Core and local in Prisma.** EF's filter applies to every read automatically (and can be bypassed with `IgnoreQueryFilters()`, which is the audit point); Prisma has no such thing, so the repository function *is* the guard.
- **SQLAlchemy adds the version predicate for you; Prisma does not.** E14 still increments explicitly (`record.version += 1`, `app/crud.py:268`) so that panel-only edits advance it; SQLAlchemy then emits `UPDATE … WHERE id = ? AND version = ?` with the old value. The `increment` in the conditional `updateMany` is the whole mechanism on Prisma; forget it and the second edit silently succeeds.
- **The stale-write exception needs a handler on every stack.** E14 maps `StaleDataError` and `IntegrityError` to 409 in one place (`app/errors.py:22-36`). On Express that is your error middleware; on ASP.NET an exception filter or `UseExceptionHandler` mapping `DbUpdateConcurrencyException` and `DbUpdateException`.
- **Pydantic's `extra="forbid"` is the default nowhere else.** Both `express.json()` and ASP.NET's binder accept unknown members unless told otherwise.

## Exercise

Port `scoped_record()` and the `If-Match` handling to an Express route with Zod and Prisma (about 40 lines), then to an ASP.NET minimal API with EF Core. Both must return 428, 400, 404 (foreign organization) and 409 (stale version) for the same four requests.

**Check.** Send the same four requests to this Python app first, so you are comparing against real behaviour rather than this description: PUT a dashboard at version 1 with no `If-Match` (428), with `If-Match: "v01"` (400), from a second organization's token with `If-Match: "v1"` (404), and with `If-Match: "v9"` (409). Practice exercise 1 in [05](05-PRACTICE.md) has the helpers to do it in a test. Your ports pass when they return the same four codes, in the same precedence: the foreign-organization request must be 404 even when its header is also stale.
