# 08. Translation: each enforced invariant on JS/TS and C#/.NET

[Course index](README.md)

Read this after chapter 03. Every invariant this Python service enforces has a named equivalent on the stacks you are training for; the table is the contract, the paragraphs after it are the differences that bite.

| invariant here | where | Express + Prisma (TypeScript) | ASP.NET Core + EF Core (C#) |
|---|---|---|---|
| a record is reachable only inside the caller's organization | `scoped_record()` (`app/crud.py:88`) | every query carries `where: { id, organizationId }`; put it in one repository function so no route can forget it | an EF Core global query filter `HasQueryFilter(r => r.OrganizationId == tenant.Id)` plus the same predicate on writes |
| unknown request fields are refused | `model_config = ConfigDict(extra="forbid")` on the Pydantic models | Zod `.strict()` at the route; the service receives the parsed type | explicit DTO classes; `JsonSerializerOptions { UnmappedMemberHandling = Disallow }` if you want the same strictness |
| a stale edit cannot overwrite a newer one | `version_id_col` (`app/models.py:103`, `:179`) | `updateMany({ where: { id, organizationId, version }, data: { ..., version: { increment: 1 } } })` and treat `count: 0` as 409 | `[ConcurrencyCheck] int Version` or `[Timestamp] byte[] RowVersion`; catch `DbUpdateConcurrencyException` and answer 409 |
| the client must say which version it saw | `If-Match` required (428) and parsed (400) in `app/crud.py` | the identical headers: a middleware answers 428 when `if-match` is absent and passes the version down | `[FromHeader(Name = "If-Match")]` on the action; `Results.StatusCode(428)` when null |
| side effects are recorded with the change and delivered later | the notification outbox (`app/services/notification_outbox.py`, `app/deliver.py`) | the same table, written on the transaction client; a worker with `SELECT ... FOR UPDATE SKIP LOCKED` | the same table; a `BackgroundService` polling with `FOR UPDATE SKIP LOCKED` (`FromSqlRaw`) |
| deduplication happens before transformation, in one transaction | pipeline ingest in the trace lab | one `$transaction` that checks the dedupe key, inserts the log, runs the transformation, writes the metric | one `DbContext` transaction doing the same four steps |
| queries have resource budgets | the SQL sandbox limits | `statement_timeout` set per session plus a row cap on `take` | `CommandTimeout` on the context plus `Take()` |

## Where the stacks differ

- **Query filters are global in EF Core and local in Prisma.** EF's filter applies to every read automatically (and can be bypassed with `IgnoreQueryFilters()`, which is the audit point); Prisma has no such thing, so the repository function *is* the guard.
- **SQLAlchemy bumps `version` for you; Prisma does not.** The `increment` in the conditional `updateMany` is the whole mechanism on Prisma; forget it and the second edit silently succeeds.
- **Pydantic's `extra="forbid"` is the default nowhere else.** Both `express.json()` and ASP.NET's binder accept unknown members unless told otherwise.

## Exercise

Port `scoped_record()` and the `If-Match` handling to an Express route with Zod and Prisma (about 40 lines), then to an ASP.NET minimal API with EF Core. Both must return 428, 400, 404 (foreign organization) and 409 (stale version) for the same four requests. Keep the two files next to this one.
