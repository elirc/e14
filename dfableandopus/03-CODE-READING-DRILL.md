# Code reading drill

Six drills for a screen-share round. Answers closed, ten minutes each. Say the Node or .NET equivalent out loud for each one; interviewers on those stacks will ask.

## Drill 1: explain this function

`app/crud.py:100-113`

```python
def check_revision(record, header):
    if header is None:
        raise HTTPException(
            status_code=428, detail="If-Match is required; load this record before changing it"
        )
    if not re.fullmatch(r'"v[1-9][0-9]{0,15}"', header):
        raise HTTPException(
            status_code=400, detail='If-Match must be a single version such as "v1"'
        )
    if header != f'"v{record.version}"':
        raise HTTPException(
            status_code=409,
            detail="This record changed. Reload it and review your draft before retrying",
        )
```

Explain the three branches, then explain the regular expression character by character.

<details>
<summary>Answer</summary>

Three distinct client situations, three distinct codes.

- **428 Precondition Required**: no header at all. The client never loaded the record, so it is not stale, it is unconditional. 428 exists for exactly this and tells a client library what to do: read, then retry conditionally. It is not a 400, because nothing about the request is malformed.
- **400**: the header exists and does not parse. The client is broken, and no reload will help.
- **409**: the header parses and disagrees with the stored version. The client is correct, the world moved. The detail string tells the user what to do, which is reload and review, not reload and resubmit blindly.

The regex, `"v[1-9][0-9]{0,15}"`:

- The literal double quotes are part of the value. An `ETag` is a quoted string, so `v1` without quotes is rejected on purpose; this is a real HTTP entity tag, not a bare number.
- `[1-9]` first: versions start at 1, so a leading zero is invalid and `"v0"` is rejected.
- `[0-9]{0,15}` allows up to sixteen digits total, which bounds the input. Without a bound, a client could send a megabyte of digits and make you do arbitrary-precision comparison work.
- `re.fullmatch`, not `re.match` or `re.search`: no trailing content. `re.match` would accept `"v1", "v2"`, which is a weak-comparison list and would silently be read as `"v1"`. A list form is genuinely valid `If-Match` syntax in HTTP, so rejecting it is a deliberate narrowing, and the detail says so: "a single version".

On .NET this is `[FromHeader(Name = "If-Match")] string? ifMatch` plus `Results.StatusCode(428)` when null. On Express it is a small middleware; the parsing is the same and only the plumbing changes.
</details>

## Drill 2: spot the bug

A **mutated** copy of the update route. The real code is `app/crud.py:250-279`. One line is out of place. Find it and say what it costs.

```python
    def update_record(
        record_id: int,
        payload,
        response: Response,
        if_match: str | None = Header(None),
        principal: Principal = Depends(get_principal),
        db=Depends(get_db),
    ):
        record = scoped_record(db, principal, resource, record_id)
        permit(principal, resource.permission or record.module, "write")
        if resource.model is SavedQuery:
            permit(principal, payload.module, "write")
        check_revision(record, if_match)
        db.execute(text("BEGIN IMMEDIATE"))
        validate_references(db, principal, resource, payload, record)
        apply_values(resource, record, payload)
        record.version += 1
```

<details>
<summary>Answer</summary>

`db.execute(text("BEGIN IMMEDIATE"))` has been moved from the top of the function to after the revision check. In the real file it is the very first statement, at `app/crud.py:258`, before `scoped_record`.

What it costs: the read that feeds every decision now happens outside the write transaction. SQLite's default is a deferred transaction, so the load, the permission check and the revision check all run as an implicit read, and only then do you take the write lock. Between the revision check and the write, another writer can commit a new version of the same row. The check said "you are at v3 and the record is at v3"; by the time you write, the record is at v4.

Two things partly save you, which is why this mutation is worth discussing rather than merely finding. `version_id_col` on the model (`app/models.py:179` for `Dashboard`) puts the old version into the `UPDATE`'s `WHERE`, so the write fails rather than clobbering. And SQLite serialises writers, so the window is narrow. The user-visible outcome is even the same, because `app/errors.py:29-36` maps `StaleDataError` to a 409 with the same reload message. The cost is in the reasoning: the permission and revision decisions were made on a read outside the transaction, and the code is now correct only because a second, independent layer happens to exist. Any check without such a backstop, such as a reference check, would be a real race.

The rule to state: `BEGIN IMMEDIATE` goes above the read because the read is part of the decision. The Postgres equivalent is that the row you decide on must be the row you locked, whether by `SELECT ... FOR UPDATE` or by a version predicate on the write.
</details>

## Drill 3: predict the status code

For each request against a dashboard with id 7, version 3, owned by organization A. The caller is authenticated to organization A with dashboard write permission unless stated.

1. `PUT /api/v1/dashboards/7` with a valid body and no `If-Match` header.
2. `PUT /api/v1/dashboards/7` with `If-Match: v3` (no quotes).
3. `PUT /api/v1/dashboards/7` with `If-Match: "v2"`.
4. `PUT /api/v1/dashboards/7` with `If-Match: "v3"` and body `{"name": "x", "descriptio": "typo"}`.
5. `PUT /api/v1/dashboards/9`, where 9 belongs to organization B, with `If-Match: "v1"`.
6. `GET /api/v1/dashboards?limit=500`
7. Any request with two `If-Match` headers.
8. `POST /api/v1/dashboards` with `Content-Encoding: gzip`.

<details>
<summary>Answers</summary>

1. **428**. `app/crud.py:101-104`.
2. **400**. The regex requires the quotes, `app/crud.py:105-108`.
3. **409**. Parses, disagrees, `app/crud.py:109-113`.
4. **422**. This is the FastAPI/Pydantic answer, not 400: an unknown field under `extra="forbid"` is a validation error, and FastAPI's default for a request-model validation failure is 422 Unprocessable Entity. Worth saying out loud that you know the difference between the framework's 422 and the boundary's own 400.
5. **404**, from `scoped_record` at `app/crud.py:95-96`. Not 403, and the revision header is never consulted, because the record lookup comes first. `tests/test_crud.py:95` covers this.
6. **422**. `limit` is declared `Query(20, ge=1, le=100)` at `app/crud.py:186`, so 500 fails the constraint at parameter parsing. Again 422, because it is a validation error, not an envelope error.
7. **400**, and from a different layer entirely: the ASGI middleware sees the duplicate before FastAPI is reached, `app/http_boundary.py:50-58`.
8. **415**, also from the middleware, `app/http_boundary.py:84-85`.

The pattern to name: envelope problems are answered by the middleware with 400/403/413/415, document problems are answered by Pydantic with 422, and business-rule problems are answered by the route with 404/409/428.
</details>

## Drill 4: explain this function

`app/services/deduplication.py:9-30`

```python
def unseen_items(db, organization_id, model, items):
    seen = set()
    fresh = []
    for item in items:
        if model is TraceSpan:
            key = (item["trace_id"], item["span_id"])
            existing = select(model.id).where(
                model.organization_id == organization_id,
                model.trace_id == key[0],
                model.span_id == key[1],
            )
        else:
            key = item.get("dedupe_key")
            existing = select(model.id).where(
                model.organization_id == organization_id, model.dedupe_key == key
            )
        if key is not None and (key in seen or db.scalar(existing) is not None):
            continue
        if key is not None:
            seen.add(key)
        fresh.append(item)
    return fresh, len(items) - len(fresh)
```

What are the two kinds of duplicate, what happens to an item with no key, and why is `organization_id` in both queries?

<details>
<summary>Answer</summary>

**Two duplicate scopes.** `seen` catches duplicates *within this batch*, which a database query cannot catch because the earlier copy has not been written yet. `db.scalar(existing)` catches duplicates *from an earlier batch*, which the set cannot catch because it is per call. You need both, and the tests are separate: `test_trace_duplicates_in_batch_are_skipped` (`tests/test_ingestion_transactions.py:201`) for the first and `test_duplicate_batch_and_retry_emit_derived_metric_once` (`:50`) for the second.

**No key means no deduplication.** `key is not None` guards both the skip and the `seen.add`, so an item without a `dedupe_key` is always kept. That is the right default: deduplication is opt-in by the client supplying a key, and inventing one from the payload's contents would silently discard two genuinely identical measurements taken a millisecond apart.

**Why the tenant predicate is in the query.** Without it, organization A's dedupe key could suppress organization B's event, which is a cross-tenant data-loss bug that no permission check would catch, because nobody read anything they should not have. Note that the trace key is the pair `(trace_id, span_id)` rather than a client-supplied string, because a span already has a natural identity.

**Return shape.** It returns the fresh items and a skipped count rather than a filtered list alone, so the caller can report "accepted 8, skipped 2" instead of silently accepting 10 and storing 8.
</details>

## Drill 5: review this diff

A colleague wants the outbox to retry automatically. Find the defects.

```diff
--- a/app/services/notification_outbox.py
+++ b/app/services/notification_outbox.py
@@
 def deliver_one(session_factory, settings, delivery_id, *, sender=send_https):
     if not settings.allow_notifications:
         raise ValueError("Set OBS_ALLOW_NOTIFICATIONS=1 for explicit operator delivery")
     with session_factory() as db:
         item = db.get(AlertDelivery, delivery_id)
         if item is None or item.status != "pending":
             raise ValueError("Only an existing pending delivery may be claimed")
         validate_destination(item.destination, settings)
-        changed = db.execute(
-            update(AlertDelivery)
-            .where(AlertDelivery.id == delivery_id, AlertDelivery.status == "pending")
-            .values(status="sending")
-        )
-        if changed.rowcount != 1:
-            raise ValueError("Another worker already claimed this delivery")
+        item.status = "sending"
         destination, payload = item.destination, {**item.payload, "delivery_id": delivery_id}
-        db.commit()
-    try:
-        sender(destination, payload, settings)
-        outcome = "sent"
-    except ValueError:
-        outcome = "failed"
-    except Exception:
-        outcome = "uncertain"
+        for attempt in range(3):
+            try:
+                sender(destination, payload, settings)
+                outcome = "sent"
+                break
+            except Exception:
+                outcome = "failed"
+        db.commit()
```

<details>
<summary>Answer: four defects</summary>

**1. The claim stopped being atomic.** `item.status = "sending"` is a read-modify-write on an object loaded a few lines earlier. The original was a conditional `UPDATE ... WHERE status = 'pending'` whose `rowcount` is the evidence that this caller won the race (`app/services/notification_outbox.py:78-84`). Two workers can now both load a `pending` row and both set it to `sending`. `test_queued_delivery_is_durable_and_claimed_once` (`tests/test_notification_outbox.py:91`) is the test that goes red.

**2. The network call now happens inside an open session, and the claim is invisible while it runs.** The original commits the claim and leaves the `with` block before sending, so nothing is pending across a socket with a five-second timeout. Here up to three sends happen before `db.commit()`. Sessions are built with `autoflush=False` (`app/db.py:37`), so `item.status = "sending"` is not even written until that commit: for the whole retry loop the row still reads `pending` to every other worker, which makes defect 1 worse. Had the change been flushed instead, the SQLite write lock would be held across all three network attempts while every other writer waits.

**3. `uncertain` has been collapsed into `failed`.** Every exception is now `failed`, which asserts something the code cannot know: that nothing was delivered. A connection that broke after the request was written may well have been processed. This is the single most consequential line in the diff, and `test_uncertain_delivery_is_not_automatically_retried_or_deleted` (`tests/test_notification_outbox.py:119`) exists to stop it.

**4. The retry itself is unsafe here, and for a reason that is not about retries.** Retrying is fine *if* the receiver deduplicates. The payload does carry `delivery_id`, which is what a receiver needs, but we have no evidence any given customer endpoint uses it. Retrying three times in a tight loop with no backoff against an endpoint that is already struggling is also a small denial-of-service. And note the subtle one: `validate_destination` raises `ValueError`, and under the original code that mapped to `failed` precisely because it happens before any packet leaves; the new code cannot distinguish it any more.

Verdict: request changes. The right version of this feature is a `claimed_at` lease and a reclaim timeout, keeping the conditional claim and the three-way outcome.
</details>

## Drill 6: predict the behaviour

A `POST /api/v1/logs/sql` request runs `SELECT message FROM log_events WHERE message LIKE '%DROP TABLE%' LIMIT 50`. (Saved queries are only stored text; nothing executes them.) Walk through what happens to it in `app/services/query_safety.py`, and then say what happens to `SELECT * FROM log_events a CROSS JOIN log_events b CROSS JOIN log_events c`.

<details>
<summary>Answer</summary>

**The first query succeeds.** This is the whole point of the design. Nothing inspects the query text for dangerous substrings, so `DROP TABLE` inside a string literal is just data. What actually decides is the SQLite authorizer callback installed at `app/services/query_safety.py:77`, which is asked about each action the prepared statement wants to perform, and a `SELECT` against a permitted table is permitted. `like` is in the `FUNCTIONS` allowlist at `app/services/query_safety.py:34`. The test is `test_sql_keywords_in_string_literals_are_valid` (`tests/test_query_safety.py:20`), and it is the test that fails first if anyone replaces this with a blocklist.

**The second query is interrupted.** A three-way cross join on a table with n rows is n cubed output rows, and it will start producing them immediately, so a row limit alone does not save the server: the engine is doing the work. Two mechanisms stop it. The `SQLITE_LIMIT_VDBE_OP` cap of 100,000 (`app/services/query_safety.py:67`) bounds the program the query compiles to, and the progress handler defined at `app/services/query_safety.py:72` and installed with a 1000-instruction interval at `app/services/query_safety.py:87` returns non-zero once the deadline passes, which aborts the statement. The caller sees **408** with "SQL query exceeded its time budget" (`app/services/query_safety.py:96-99`) rather than a hung worker, and the connection is closed in the `finally` at `app/services/query_safety.py:104-105`. Note the ordering in the handler: an unsupported query that is not timed out falls through to 400 instead (`app/services/query_safety.py:100-103`), so the two failure kinds keep different codes. `test_cross_join_query_is_interrupted` (`tests/test_query_safety.py:52`) covers it.

**What neither of them catches**, and the reason `bounded_rows` exists separately: a query returning fifty rows whose JSON columns are megabytes each. Rows are bounded, operations are bounded, time is bounded, and bytes need their own budget, which is the 8 MiB `MAX_RESULT_BYTES` at `app/services/query_safety.py:10`. It is enforced twice: once on the raw SQL result at `app/services/query_safety.py:92-93`, and once row by row for ORM-backed listings in `bounded_rows` at `app/services/query_safety.py:45-53`, which also turns a stored non-finite float into a 400 instead of invalid JSON.
</details>
