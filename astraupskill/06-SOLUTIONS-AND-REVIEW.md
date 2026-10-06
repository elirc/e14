# Compare decisions, not just finished code

Use this after attempting [the practice tasks](05-PRACTICE.md). The code below is not in the repository. Each patch was applied to a scratch copy of this code on 2026-10-06 and run against the Checks in 05 together with `tests/test_crud.py`, `tests/test_ingestion_transactions.py`, `tests/test_contracts_and_auth.py`, `tests/test_mvp.py`, `tests/test_query_safety.py` and `tests/test_trace_alert_stream.py`. All passed (76 cases), so you know these patches work and do not break their neighbours. They are still one answer each, not the only answer.

## Exercise 1: reading the status ladder

A logs reader can list saved logs queries because `list_records` computes the readable modules and filters with `SavedQuery.module.in_(modules)` (`app/crud.py:196-204`). It cannot create one because `create_record` calls `permit(principal, resource.permission or payload.module, "write")` (`app/crud.py:229`) and `logs:read` does not include `logs:write`. Saving never executes the text: no code in `app/` reads `query_text` except serialization.

The ladder is three checks in one function, `check_revision` (`app/crud.py:100-113`): `None` → 428; anything not matching `"v[1-9][0-9]{0,15}"` exactly → 400 (so `"v01"`, `W/"v1"`, `*` and an unquoted `v1` all fail); a well-formed but different version → 409. A foreign organization's ID never reaches it: `scoped_record` raises 404 first (`app/crud.py:95-96`). If your predictions differed, find which of these three facts you missed.

## Exercise 2: the filter belongs before counting and pagination

```python
        offset: int = Query(0, ge=0, le=10000),
        name_contains: str | None = Query(None, min_length=1, max_length=120),
        principal: Principal = Depends(get_principal),
        db=Depends(get_db),
    ):
        query = select(resource.model).where(
            resource.model.organization_id == principal.organization_id
        )
        if name_contains is not None and resource.model is Dashboard:
            query = query.where(Dashboard.name.contains(name_contains, autoescape=True))
```

Two added lines in `list_records` (`app/crud.py:184-209`); everything after them, the permission branch, the count at `:205` and the page at `:208`, is unchanged, which is the point. The relationship to defend in review:

```text
organization scope → validated filter → filtered total → stable ordering → requested page
```

`autoescape=True` compiles to `dashboards.name LIKE '%' || '0/%' || '%' ESCAPE '/'`, so `100%` is a literal search. Without it, parameter binding still prevents SQL injection, but `%` would match anything; a reviewer should not have to guess which you meant. `min_length=1` makes `?name_contains=` a 422 instead of "match everything"; `max_length=120` matches the `Name` type's limit (`app/schemas.py:22`). The match is case-insensitive only because SQLite's `LIKE` is case-insensitive for ASCII; on Postgres the same SQLAlchemy call is case-sensitive, so state the contract and test it.

Weak submissions filter `rows` in Python after line 208 (the page shrinks and `X-Total-Count` lies), or test with three rows, which cannot distinguish filter-before from filter-after. The 25-row fixture in the Check exists to make that difference visible. Because `list_records` is shared by all five resources, the `resource.model is Dashboard` guard keeps the parameter inert elsewhere; a cleaner long-term design would put a `filterable` field on the `Resource` descriptor (`app/crud.py:39-45`).

## Exercise 3: a transformation needs an explicit failure policy

```python
# app/contracts.py, inside `required`
        "lowercase_field": {"field"},

# app/services/pipelines.py, a new branch in _apply_steps before route_stream
        elif step_type == "lowercase_field":
            field = step["field"]
            for container in ("attributes", "labels"):
                if container in current and field in current[container]:
                    value = current[container][field]
                    if not isinstance(value, str):
                        raise TypeError(f"lowercase_field needs a string at {field}")
                    current[container][field] = value.lower()
```

Policy chosen: absent field leaves the item unchanged; a string is lowercased; `null` or any non-string fails that pipeline for the whole batch. Leaving non-strings unchanged is equally defensible for a cosmetic step; choose by the pipeline's purpose and say so. The contract change also gets the `field` name validated for free by the existing loop at `app/contracts.py:64-66`.

Nothing else is needed for fail-open, and that is the lesson. `_apply_steps` mutates a deep copy (`app/services/pipelines.py:31`), derived metrics accumulate in `pipeline_derived` (`:108`) and reach `all_derived` only after the loop finishes (`:133`), and the `except` at `:134-139` leaves `processed` pointing at the untransformed list. A version that edited `item` in place, or appended to `all_derived` per item, would leak half a batch. Note that the `except` names `ValueError, TypeError, HTTPException`; a `KeyError` from a step would escape it and fail the whole ingest request with a 500, which is a reason to raise one of the caught types deliberately.

## Exercise 4: retention runs inside the ingest transaction

What you reproduced: `ingest_logs` adds the rows, flushes (`app/services/ingestion.py:76`), then calls `maybe_enforce_retention` (`:77`), which deletes every row in the organization older than its stream's cutoff (`app/services/common.py:98-118`), including the rows just added. The response was computed from the loop counter, not from what survived, so it says `accepted: 1`. The same applies to derived metrics written to `metrics-default` and to traces (`start_ts`). Because the row is gone, its `dedupe_key` no longer protects a retry.

One verified contract is to refuse such events explicitly, before deduplication:

```python
# app/services/ingestion.py, in ingest_logs after validate_payload_size
    cutoff = utcnow() - timedelta(days=stream.retention_days)
    if any(event["timestamp"] < cutoff for event in events):
        raise HTTPException(
            status_code=422, detail="Event timestamp is older than this stream's retention"
        )
```

(plus `from datetime import timedelta`, `from fastapi import HTTPException`, and `utcnow` from `app.security`). Its trade-off: one stale event rejects the whole batch, which is consistent with how the other ingest validations behave but harsh for a backfill. The alternative, skipping and reporting `{"expired": n}`, keeps the batch but changes the response shape for every client. Either is better than a count that does not describe the database. Also note what this patch does not cover: an event routed by a pipeline to a stream with a shorter retention.

## Exercise 5: a history panel needs request ownership

If a user selects pipeline A, starts loading its history, then selects B, A's late response must not render under B's title. The workspace today avoids the race by disabling every control while a request is pending (`controls()` and `action()`, `app/web/app.js:38-56`); that is simple and correct, at the cost of responsiveness. A request-generation counter (increment on each selection; ignore responses whose generation is stale) keeps the UI responsive and needs a deliberate test with a delayed response.

Show "No runs yet" only after a successful empty response. The API already keeps private values out of history: the failed-run message is a fixed string (`app/services/pipelines.py:136-138`), not the exception text.

## Exercise 6: reviewing a conflict does not lock anything

The test you wrote passes against today's code because the server's only question is whether one header equals one row's version (`app/crud.py:109`), and the browser's reviewed merge simply adopts the latest server version as its new base (`app/web/app.js:183`). Nothing grants B a lease.

For nested panel merges, identity comes first. Matching panels by array position fails when one editor reorders; matching by title fails on duplicates and renames; matching by database ID fails here specifically, because `apply_values` clears and re-inserts every panel on each save (`app/crud.py:174-177`), so IDs change on every edit (you saw the `DELETE` and `INSERT` in [03](03-WORKED-CHANGE.md)). A real deep merge needs a client-stable panel key, a tombstone policy for delete-versus-edit, and an ordering rule. The whole-field comparison avoids pretending those are solved.

## Exercise 7 and 8: cursors and claims

A keyset cursor is `WHERE id > :after_id ORDER BY id LIMIT :n`, added after the module predicate. A deleted cursor row needs no special case. It prevents duplicates and gaps among rows that existed when page 1 was read; it does not make a new row's appearance predictable, so do not write "snapshot" in the PR.

For a job table, copy the outbox's two conditional updates. This is unsafe:

```text
read pending item → do side effect → mark done
```

Two workers can both read `pending`. `deliver_one` instead runs `UPDATE … SET status='sending' WHERE id=? AND status='pending'`, treats `rowcount != 1` as "someone else won", and commits before the side effect (`app/services/notification_outbox.py:78-86`). Its final update is also conditional on `status == 'sending'` (`:97-104`), so an operator who changed the row meanwhile is not silently overwritten. A crash after claiming leaves `sending`; neither state is reset automatically. A recovery tool needs a lease (`claimed_at`) and, for safe replays, a receiver-side idempotency key; the outbox already sends `delivery_id` for that (`:85`).

## Exercise 9: the fingerprint includes the measured value

`fingerprint = sha256(f"{alert.id}:{value}:{threshold}:{operator}")` (`app/services/alerts.py:95-97`). Dedupe only suppresses a repeat with the same value inside the window (`:102-107`), so a log count that climbs 1, 2, 3 during an incident pages three times. This behaviour predates the hardening: the original `docs/original/app/services/alerts.py.txt:75` builds the same string. A "same incident" key would drop `value` and add state: fire on the transition from not-triggered to triggered, and stay quiet while it remains triggered. Separately, the read in `evaluate_alert_rule` and the write in `dispatch_notifications` are not inside `BEGIN IMMEDIATE`, so two concurrent evaluations could both see the old fingerprint. That is a reasoned risk; no test exercises it.

## Senior review notes on the current code

These are findings a reviewer would raise on this codebase as it stands. Each has its evidence.

1. **Ingest can report accepted rows that retention deletes in the same transaction** (exercise 4). `app/services/ingestion.py:77` with `app/services/common.py:98-118`; reproduced by the exercise 4 Check. Highest-impact item: the response is wrong and dedupe silently stops protecting.
2. **Fail-open also skips redaction.** When any step of a pipeline fails for one item, the whole pipeline is skipped for the batch (`app/services/pipelines.py:134-139`), including its `redact` step. With the trace-lab pipeline (enrich, redact `customer_email`, `logs_to_metric`), an event with `"elapsed": "unknown"` is stored with `customer_email` in clear text and no `environment` tag; verified on 2026-10-06. If a pipeline exists to remove personal data, fail-open is the wrong policy for it: either fail closed (reject the batch) or run redaction as a separate pipeline that cannot fail on value types.
3. **A non-2xx webhook response is recorded as `uncertain`, not `failed`.** `send_https` raises `RuntimeError` for it (`app/services/notification_outbox.py:64-65`), and only `ValueError` maps to `failed` (`:90-92`). Conservative, since a 500 may follow partial processing, but a 400 or 404 is a definite refusal and will now sit in the operator queue. Verified with a fake sender that raises `RuntimeError`: outcome `uncertain`.
4. **The per-item dedupe query in each ingest loop is redundant.** `unseen_items` already removed stored and in-batch duplicates (`app/services/ingestion.py:27`), and no pipeline step can change `dedupe_key`, yet `:36-44` (logs), `:100-107` (metrics) and `:142-151` (traces) query again per item, up to 1,000 extra queries per request. Harmless under `BEGIN IMMEDIATE`; worth deleting or commenting.
5. **The rate limiter runs after the write lock is taken.** `BEGIN IMMEDIATE` is at `app/services/ingestion.py:21`, `enforce_rate_limit` at `:23`. A client already over its limit still serializes against every other writer before getting 429. Move the check above the `BEGIN`. The limiter itself is an in-process dict (`app/services/common.py:71-89`), so it resets on restart and is per-process; `VERIFICATION.md` already lists "no distributed rate limiter".
6. **Dead code.** `upsert_dashboard` (`app/services/dashboards.py:11`) and `membership_for_principal` (`app/deps.py:105`) have no callers in `app/`. Delete them or a future contributor will extend the wrong function.
7. **Saved-query detail answers 403, not 404, for a module the caller cannot read** (`app/crud.py:217-218`, asserted at `tests/test_crud.py:150`). That confirms existence, but only within the caller's own organization, so it is a deliberate and acceptable choice; say so in a comment.

## A mid-level review checklist

For a proposed CRUD change, answer these in connected prose:

- Which user action changes, and what does success look like?
- Which values come from untrusted input, and where are they validated?
- Which organization and permission checks apply, including changes of module or ownership?
- Which writes must commit together, and what happens after a failure halfway through?
- What happens if two requests race or a response is lost?
- How does the change affect existing data and existing clients?
- Which test would fail if the naive bug returned?

Review scope as carefully as correctness. A small filter should not trigger a framework rewrite. A new column needs an explicit migration (`app/migrate.py`); an existing-field filter does not. When your change alters a tested boundary, rerun the affected files and record the actual result rather than copying an old passing count.
