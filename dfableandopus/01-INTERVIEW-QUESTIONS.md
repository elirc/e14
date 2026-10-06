# Interview questions: E14 observability platform

Marked **J** (junior) or **M** (mid). Because the code is Python and most target roles are not, several answers end with the sentence you would add on a Node or .NET stack, drawn from `astraupskill/08-TRANSLATION.md`.

## Screening

### Q1 (J). What is this application and what are its entities?

A multi-organization observability service. Five configuration resources are full CRUD: streams, dashboards, alerts, pipelines and saved queries, declared as a tuple of `Resource` descriptors in `app/crud.py` and registered by one generic factory, `register_resource(router, resource)` at `app/crud.py:180`. Telemetry is three ingest-and-query resources: log events, metric points and trace spans. Everything hangs off an organization, which is the tenant.

### Q2 (J). Walk the request path for updating a dashboard.

ASGI middleware first: `LocalHTTPBoundary.__call__` at `app/http_boundary.py:34` inspects raw headers before FastAPI sees them. Then FastAPI's dependency injection resolves `get_principal` and `get_db`. Then the route closure `update_record` at `app/crud.py:250`, which does these things in order: open the write transaction with `BEGIN IMMEDIATE`, load the record through the tenant-scoped lookup, check permission, check the revision header, validate references, apply values, bump the version, write an audit row and commit. The `ETag` header on the response is `f'"v{record.version}"'` (`app/crud.py:278`).

### Q3 (J). Where is tenancy enforced?

In one function. `scoped_record(db, principal, resource, record_id)` at `app/crud.py:88` selects with two predicates, `id == record_id` and `organization_id == principal.organization_id`, and raises a 404 when nothing comes back. Note the status: a record belonging to another organization is a 404, not a 403, because a 403 would confirm that the id exists. List queries apply the same organization predicate at `app/crud.py:191-193`.

On Node this becomes `where: { id, organizationId }` inside a single repository function, because Prisma has no global filter and the function *is* the guard. On .NET it becomes an EF Core `HasQueryFilter(r => r.OrganizationId == tenant.Id)`, which applies to every read automatically, with the audit point being anywhere someone calls `IgnoreQueryFilters()`.

### Q4 (J). Which boundary validates, and what does it reject?

Two boundaries, deliberately separate. The ASGI middleware handles what is wrong about the HTTP envelope: a repeated `host`, `origin`, `authorization`, `content-length`, `content-type` or `if-match` header is 400 (`app/http_boundary.py:50-58`), a non-local host is 403 (`app/http_boundary.py:73`), a compressed body is 415 (`app/http_boundary.py:85`), and a declared `content-length` over the configured limit is 413 before the body is read (`app/http_boundary.py:92-93`). Pydantic handles what is wrong about the document, via `model_config = ConfigDict(extra="forbid", allow_inf_nan=False, validate_default=True)` at `app/schemas.py:65`. The boundary rejects the envelope so the schema never sees it, and the schema rejects unknown fields so the service never sees them.

### Q5 (J). Why is `extra="forbid"` worth having?

Because silently ignoring an unknown field is how a client ships a typo into production and believes it took effect. Sending `{"retention_day": 30}` instead of `retention_days` should be a 422 naming the unknown field, not a 200 with the default retained. It is Pydantic's non-default here; the equivalents are Zod's `.strict()` at the route and `JsonSerializerOptions { UnmappedMemberHandling = Disallow }` in ASP.NET, neither of which is on by default either.

### Q6 (M). How does the service prevent a stale write?

Two independent mechanisms, which is the point. At the HTTP layer, `check_revision(record, header)` at `app/crud.py:100` requires the client to say which version it saw: no `If-Match` is 428, a header that does not match `"v<digits>"` is 400, and a header that does not equal the current version is 409. At the ORM layer, every versioned model sets `__mapper_args__ = {"version_id_col": version}` (for example `app/models.py:103` on `Stream` and `app/models.py:179` on `Dashboard`), so SQLAlchemy adds the old version to the `WHERE` clause of the `UPDATE` and raises if zero rows matched. The header check catches a client that loaded stale data; the version column catches a competing commit that landed between our read and our commit.

### Q7 (M). What does the list endpoint guarantee about pagination?

Bounded and ordered, not snapshot-isolated. `limit` is `Query(20, ge=1, le=100)` and `offset` is `Query(0, ge=0, le=10000)` (`app/crud.py:186-187`), so a client cannot request an unbounded page or a deep offset. Ordering is `order_by(resource.model.id)` before `offset` and `limit` (`app/crud.py:208`), so the sequence is deterministic for a stable dataset. `X-Total-Count` is computed from the same filtered query before pagination is applied (`app/crud.py:205-206`), so the count and the rows describe one set. What it does not give you is stability under concurrent insertion or deletion; rows can move between pages. That limit is stated in `astraupskill/VERIFICATION.md` rather than glossed over.

### Q8 (M). What is a `Principal` and how is permission decided?

A principal carries a role, a scopes list, an organization id and a user id. `permit(principal, module, action)` at `app/crud.py:83` composes the permission string as `f"{module}:{action}"` and raises 403 with the missing permission named in the detail. Saved queries are the interesting case: they have no fixed permission, so the module comes from the record or the payload, and `update_record` checks write permission on **both** the stored module and the payload's module (`app/crud.py:260-262`), which is what stops a user moving a saved query into a module they cannot write.

## Deep dive

### Q9 (M). Why does `update_record` bump the version even when the values are unchanged?

Because a version is a statement about "the record you are looking at", not about "the values you can see". A panel-only edit changes a dashboard's children without touching a dashboard column, and a client holding the old version must be told its view is stale. The code does it explicitly at `app/crud.py:266-268` with a comment saying so, and `tests/test_crud.py:190`, `test_panel_only_change_advances_dashboard_revision`, pins it. The trade-off is chatty invalidation: two clients that both save identical values will still conflict with each other.

### Q10 (M). Why `BEGIN IMMEDIATE` and why at the top?

SQLite defaults to deferred transactions, which take a write lock only at the first write. That means a read-then-write sequence can begin as a reader, and the write lock acquisition can then fail with a busy error after the decision has already been made. `db.execute(text("BEGIN IMMEDIATE"))` at `app/crud.py:258` takes the write lock up front, so the read that feeds the decision and the write that acts on it are inside the same exclusive transaction. Note where it sits: **before** `scoped_record`, not after, because the load is part of the decision.

The Postgres equivalent of this concern is not a statement but a choice: either `SELECT ... FOR UPDATE` on the row you are about to modify, or an optimistic version predicate and a retry, which is what `version_id_col` already gives you.

### Q11 (M). Walk me through pipeline ingestion. What is the ordering and why?

Deduplicate, then transform, then write, all inside one transaction. `unseen_items(db, organization_id, model, items)` at `app/services/deduplication.py:9` builds the key first: for trace spans it is the pair `(trace_id, span_id)`, for logs and metrics it is `dedupe_key`. It checks the key twice, against a `seen` set for duplicates within the same batch and against the database for duplicates from a previous batch (`app/services/deduplication.py:25`), and returns the fresh items plus a skipped count.

The ordering matters because the transform produces derived data. If you transformed first and deduplicated after, a retried batch would compute derived metrics twice and then discard the second copy, which is wasteful and, if the transform has any effect other than its return value, wrong. `tests/test_ingestion_transactions.py:50`, `test_duplicate_batch_and_retry_emit_derived_metric_once`, is the test for the happy case, and `test_failed_batch_transform_discards_partial_derived_metrics` at line 70 is the one for the failure case: a transform that raises must leave no derived metric behind. Note what buys that: not a rollback (the request still commits the original logs and a failed `PipelineRun`), but the per-pipeline `pipeline_derived` list that only joins the accepted set after every item succeeded (`app/services/pipelines.py:108`, `:130-133`).

### Q12 (M). Describe the notification outbox and the state machine.

`deliver_one` at `app/services/notification_outbox.py:70` is the whole thing, and it is deliberately not reachable from HTTP. States are `pending`, `sending`, `sent`, `failed`, `uncertain`. It refuses to run at all unless `settings.allow_notifications` is set (`app/services/notification_outbox.py:71-72`). It claims a delivery with a conditional update, `WHERE id = :id AND status = 'pending'` set to `sending`, and treats `rowcount != 1` as "another worker already claimed this delivery" (`app/services/notification_outbox.py:78-84`). It then commits the claim and closes the session **before** sending, so the network call is not holding a transaction open.

The outcome mapping is the interesting design. A `ValueError` means validation failed before any packet left, so the outcome is `failed`. Any other exception means the receiver might have accepted the request before the connection broke, so the outcome is `uncertain` and the comment at `app/services/notification_outbox.py:93-96` says explicitly: do not automatically send it again.

### Q13 (M). Defend `uncertain`. An interviewer will say "just retry".

Retry is correct only if the receiver is idempotent, and this service cannot know that a customer's webhook endpoint is. The payload does include `delivery_id` (`app/services/notification_outbox.py:85`), which is exactly what a receiver needs to deduplicate, so the strong version of this answer is: "we give the receiver the key it needs to be idempotent, and until we know it uses one, an ambiguous outcome is a human decision rather than a duplicate page at 3am." `tests/test_notification_outbox.py:119`, `test_uncertain_delivery_is_not_automatically_retried_or_deleted`, pins it, and `astraupskill/VERIFICATION.md` states plainly that a crashed claim can remain `sending` and is not automatically replayed.

### Q14 (M). The webhook sender does something unusual with DNS. What and why?

It resolves once and connects to the resolved address rather than the hostname. `send_https` at `app/services/notification_outbox.py:31` validates the destination, calls `socket.getaddrinfo`, rejects it if **any** returned address fails `ipaddress.ip_address(...).is_global` (`app/services/notification_outbox.py:34-35`), then builds a `PinnedHTTPS` subclass whose `connect` opens a socket to that address while keeping the hostname for TLS verification (`app/services/notification_outbox.py:40-49`).

That is a DNS-rebinding defence: without it a hostname can resolve to a public address during the check and to `169.254.169.254` during the connection, which is server-side request forgery pointed at your own metadata service. The comment at `app/services/notification_outbox.py:36-37` states it: a second DNS lookup cannot change the target. It is layered on top of HTTPS-on-443-only, no credentials or fragment, and an `OBS_WEBHOOK_HOSTS` allowlist (`app/services/notification_outbox.py:17-27`), all checked before DNS is consulted.

### Q15 (M). You expose a SQL query surface. How is that not a disaster?

Four budgets, none of which is string filtering. `execute_subset` at `app/services/query_safety.py:58` sets `PRAGMA query_only=ON`, installs a SQLite authorizer that denies by default and permits only `SELECT`, a `READ` of the one allowed table and functions in an allowlist (`app/services/query_safety.py:77-86`), sets six engine limits including SQL length 10,000, expression depth 50 and 100,000 VDBE ops (`app/services/query_safety.py:62-67`), and installs a progress handler that interrupts past a deadline, producing 408 (`app/services/query_safety.py:87`, `:96-99`). Bytes get their own budget: `MAX_RESULT_BYTES` is 8 MiB (`app/services/query_safety.py:10`), enforced on the raw result at `:92-93` and row by row in `bounded_rows` at `:40`.

The test that shows the approach is `tests/test_query_safety.py:20`, `test_sql_keywords_in_string_literals_are_valid`: a query containing `DROP` inside a string literal must work, which is only possible if you are not blocklisting substrings.

### Q16 (M). What breaks if I delete the `permit` call at `app/crud.py:260`?

Every test that asserts a read-only principal cannot write. Concretely, `tests/test_crud.py:140`, `test_saved_queries_are_module_scoped_and_read_does_not_grant_write`, goes red. What does *not* break is tenancy, because `scoped_record` on the line above still constrains the lookup to the caller's organization, which is the argument for keeping the two concerns in two functions: deleting one does not silently disable the other.

### Q17 (M). What breaks if I move `check_revision` above `scoped_record`?

It will not run, because `check_revision` takes the record. Making it run would mean checking the header before knowing the record exists, which changes the status code for a nonexistent id from 404 to 428 or 409 and leaks whether an id exists in another organization. Order here is a security property, not a style preference.

### Q18 (M). The course mentions an explicit migration. What is the design?

Migration is refused-by-default rather than automatic. `tests/test_database_foundation.py` names the rules: `test_explicit_migration_is_additive_and_idempotent` at line 57, `test_duplicate_email_preflight_preserves_legacy_schema` at line 77, `test_existing_missing_indexes_require_explicit_migration` at line 97 and `test_incomplete_database_is_not_silently_repaired` at line 105. The last one is the philosophy: a database that is not in a shape the code understands produces a startup error, not a best-effort repair. The preflight checks for inconsistent references and duplicate deduplication keys and refuses to choose which historical row to discard, because that is a business decision.

Legacy naive timestamps are read as UTC, which is documented as a judgement call in `astraupskill/VERIFICATION.md`: the original offset may already have been lost, so any other interpretation would be inventing data.

## Behavioral

### Q19 (J). Tell me about a correctness property you had to design rather than code.

**S**: Two users editing the same dashboard in two browser tabs. **T**: Decide what "save" means when the record moved underneath you. **A**: I made the version part of the contract instead of hiding it. The client receives an `ETag` of `"v<n>"` on every single-record read and write and must present it as `If-Match` on every write, and I gave the three failure modes three different codes: 428 when the header is missing, because the client never loaded the record; 400 when it is malformed, because the client is broken; and 409 when it is merely stale, because the client is fine and the data moved. I deliberately did not auto-merge server-side. The browser computes a field-level three-way merge and the "apply reviewed merge" button updates the form without saving, so the human decides and the next save is still revision-protected. **R**: The Chromium harness in `scripts/check_browser.py` drives two real tabs through it and asserts that tab B's draft survives the 409 and that the server still holds tab A's value.

### Q20 (M). Tell me about a time you chose not to automate a recovery.

**S**: Webhook delivery for alert notifications. **T**: Decide what happens when the connection breaks after the request was sent. **A**: I split the failure space by what we actually know. A validation failure happens before any packet leaves, so it is unambiguously `failed`. Anything else is ambiguous: the receiver may have processed it. I made that a distinct terminal state, `uncertain`, and wrote the reason in the code rather than a ticket. What I did do was put `delivery_id` in the payload so the receiver can deduplicate, which converts our problem into a solvable one on their side. **R**: The behaviour is pinned by `test_uncertain_delivery_is_not_automatically_retried_or_deleted` in `tests/test_notification_outbox.py:119`, and the limitation is written into `astraupskill/VERIFICATION.md` instead of being claimed as solved.

### Q21 (M). Tell me about verification you did not trust.

**S**: The delivery evidence recorded the test count as the number of test functions. **T**: Make the reported number mean something. **A**: The suite uses `pytest.mark.parametrize` in ten places, so 62 test functions collect as 106 cases. Those are different numbers with different meanings: 62 is how many behaviours are described, 106 is how many cases pytest collects and runs. I measured both from `tests/` and restated `VERIFICATION.md` and `evidence.json` to say both. **R**: The record now distinguishes the Python regression suite, the real browser workflow and packaging checks, and says what each one does not establish, including that no real webhook or Slack message was ever sent and that outbox tests use fake senders and mocked DNS.

### Q22 (J). Tell me about documenting a limitation instead of fixing it.

Offset pagination. It is stable by id for a stable dataset and it is not a snapshot: rows move between pages when other users insert or delete. I could have called it "stable pagination" and moved on; instead the course names cursor pagination as a later exercise and `astraupskill/VERIFICATION.md` states the limit in the same paragraph as the guarantee. The reason is that the next engineer reads the guarantee and builds on it, so the guarantee has to be the true one.

## Follow-ups an interviewer asks next

### F1. "428 is unusual. Why not just 400?"

Because 400 means "your request was malformed" and this request is not malformed; it is incomplete in a specific, recoverable way. 428 Precondition Required exists exactly for "you must make this request conditional", and it tells a client library what to do next, which is reload and retry with the header. I use 400 for a malformed header value, which is the genuinely broken case (`app/crud.py:105-108`).

### F2. "SQLAlchemy already has `version_id_col`. Why also check the header?"

They catch different things. The version column catches a commit that landed between our read and our commit, inside one request. The header catches a client that read the record five minutes ago and is now writing a value based on a view of the world that no longer exists, which the database cannot detect because our read in *this* request was perfectly fresh. On Prisma there is no `version_id_col`, so both jobs collapse into the conditional `updateMany` with `version: { increment: 1 }`, and forgetting the increment makes the second edit silently succeed.

### F3. "How would you move the outbox from operator-triggered to a background worker?"

The claim is already written for it: the conditional update from `pending` to `sending` is the claim, and `rowcount != 1` already means "somebody else got it". What is missing is a lease, since a worker that crashes between claim and outcome leaves the row in `sending` forever. I would add `claimed_at` and a reclaim rule with a timeout, and on Postgres use `SELECT ... FOR UPDATE SKIP LOCKED` to pick the batch. That is the same design `astraupskill/08-TRANSLATION.md` names for both a Node worker and an ASP.NET `BackgroundService`.

### F4. "What is the weakest part of this codebase?"

Create requests. CRUD writes use revisions, but a create has no operation receipt, so a client that gets a broken connection after POSTing cannot tell whether the record exists without going and looking. The honest instruction today is in `astraupskill/VERIFICATION.md`: inspect state after an uncertain write before retrying. The fix is a client-supplied idempotency key on create, stored unique, which is the same shape as the dedupe key ingestion already uses.
