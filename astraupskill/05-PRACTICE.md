# Practice: move from guided edits to independent design

Complete each task in a small branch or a separate copy of the project. Keep the learning database separate from any existing application data. Before writing code, record the invariant you will preserve and one example that would break a naive implementation. The tasks are exercises; they are not claims about features already implemented. Read [02b](02b-CONCEPTS-BEFORE-PRACTICE-3.md) before exercise 3.

Every **Check** below was run against the code as it is in this repository on 2026-10-06. Where a check says "today", it describes the current behaviour your change must alter. New tests go in `tests/` and reuse the helpers that already exist there: `make_client`, `bootstrap_org`, `create_org` and `auth` from `tests/test_mvp.py:11-60`, and `scoped_token` from `tests/test_crud.py:125`. Run one file at a time while you work (`python -m pytest -q tests/<file>.py`); the whole suite takes several minutes.

A minimal fixture you can copy into any new test file:

```python
import pytest
from test_mvp import auth, bootstrap_org, create_org, make_client


@pytest.fixture
def ws(tmp_path):
    with make_client(tmp_path) as client:
        yield client, auth(bootstrap_org(client, "acme", "admin@acme.example.com"))
```

## 1. Predict status codes without changing code

**Goal.** Explain, before running anything, why a logs reader can see but not save a query, and how the revision ladder answers four different `If-Match` mistakes.

**Hints.** Read `permit` and `create_record` (`app/crud.py:83-85`, `:229`), then `check_revision` (`app/crud.py:100-113`) and `scoped_record` (`app/crud.py:88-97`). Saved queries have no fixed permission (`app/crud.py:73-79`), so the module in the payload decides.

Write your predictions for these requests, then encode them in `tests/test_my_predictions.py`:

1. A token created with `scoped_token(client, headers, ["logs:read"])` POSTs `{"module":"logs","name":"Checkout errors","query_text":"SELECT message FROM log_events WHERE level = 'error'"}` to `/api/v1/saved-queries`.
2. After creating dashboard "Ops" (version 1), PUT `{"name":"Ops2"}` with: no `If-Match`; `If-Match: "v01"`; `If-Match: W/"v1"`; `If-Match: "v9"`; `If-Match: "v1"`. Then DELETE with `If-Match: "v1"`.
3. A token for a second organization (`create_org`) GETs and PUTs the first organization's dashboard.

**Check.** Your file passes with: 403 for (1); 428, 400, 400, 409, then 200 with `ETag: "v2"`, then 409 for the delete in (2); 404 and 404 for (3). Then name the existing test that already covers each: `test_saved_queries_are_module_scoped_and_read_does_not_grant_write` (`tests/test_crud.py:140`), `test_full_crud_requires_current_revision_and_audits` (`:64`), `test_cross_tenant_records_are_not_exposed` (`:95`). Finally, explain in one sentence why saving a query never executes it (search `app/` for any caller of `SavedQuery.query_text`; there is none).

## 2. Add a bounded dashboard-name filter

**Goal.** `GET /api/v1/dashboards?name_contains=<text>` returns only matching dashboards, and `X-Total-Count` counts the filtered set.

**Hints.** The list closure is `list_records` (`app/crud.py:184-209`). The count is taken from a subquery of `query` at `:205`, and order/offset/limit are applied at `:208`, so there is exactly one correct place for the predicate. Declare the parameter the way `limit` and `offset` are declared (`:186-187`). Decide whether `%` and `_` are wildcards or literal characters; SQLAlchemy's `.contains(..., autoescape=True)` makes them literal. SQLite's `LIKE` is case-insensitive for ASCII, which may or may not be the contract you want. Reset pagination in the browser when the filter changes (`offset` lives in `app/web/app.js`).

**Check.** Today the parameter is silently ignored: with four dashboards, `?name_contains=checkout` returns all four and `X-Total-Count: 4`. Write the test first and watch it fail for that reason. After your change, with 25 dashboards named `board-00` … `board-24` plus "Checkout health" and "100% uptime": `?name_contains=checkout` returns only "Checkout health" with `X-Total-Count: 1`; `?name_contains=0%25` (a URL-encoded `0%`) returns only "100% uptime"; the unfiltered list still reports 27; an empty value and a 121-character value both return 422; a second organization's token gets `[]`. A reference solution that passes exactly these assertions is in [06](06-SOLUTIONS-AND-REVIEW.md#exercise-2-the-filter-belongs-before-counting-and-pagination).

## 3. Extend a pipeline with `lowercase_field`

**Goal.** A new step `{"type":"lowercase_field","field":"environment"}` turns `{"attributes":{"environment":"PROD"}}` into `{"attributes":{"environment":"prod"}}` (or the same in metric `labels`) without breaking the whole-batch fail-open policy.

**Hints.** There are two places to change: the contract (`required` in `validate_pipeline_definition`, `app/contracts.py:49-56`) and the runtime (`_apply_steps`, `app/services/pipelines.py:28-82`). Decide the policy for an absent field, `null` and a non-string. Raising `TypeError` inside `_apply_steps` is enough to trigger the existing `except` at `app/services/pipelines.py:134-139`. Do not mutate the input dictionary; `_apply_steps` already deep-copies at `:31`.

**Check.** Today, creating a pipeline with that step returns 422 ("Unsupported pipeline step"). After your change, with a pipeline `[lowercase_field environment, logs_to_metric latency from elapsed]`: one event `{"environment":"PROD","elapsed":3}` returns `{"accepted":1,"skipped":0,"derived_metrics":1}` and is stored as `prod`. A second batch of two events, where the second has `"environment": 7`, returns `{"accepted":2,"skipped":0,"derived_metrics":0}`; both events are stored untransformed (`PROD` and `7`), only one `MetricPoint` exists in total, and the `PipelineRun` statuses in id order are `["success", "failed"]`.

## 4. Reproduce and decide: an accepted event that is never stored

**Goal.** Prove that an ingest response can report an event as accepted although nothing was stored, then choose and implement a contract.

**Hints.** Follow `ingest_logs` (`app/services/ingestion.py:18-79`) to the call at `:77`, then read `maybe_enforce_retention` (`app/services/common.py:98-118`). Default streams keep 14 days (`app/services/common.py:53`). `Timestamp` (`app/schemas.py:29`) requires an offset but sets no lower bound.

**Check.** This reproduction passes today. With a `logs_to_metric` pipeline, POST one event whose timestamp is 20 days ago and whose `dedupe_key` is `late-1`: the response is `{"accepted":1,"skipped":0,"derived_metrics":1}`, yet `LogEvent` and `MetricPoint` both count 0 afterwards, and repeating the same request reports `accepted: 1` again, because the dedupe key's row is gone. Then pick a contract (reject with 422, or accept-and-report an `expired` count) and write the test that pins it; your reproduction test must now fail, and `tests/test_ingestion_transactions.py` must still pass. One verified option is in [06](06-SOLUTIONS-AND-REVIEW.md#exercise-4-retention-runs-inside-the-ingest-transaction).

## 5. Add a read-only pipeline history panel

**Goal.** In the browser, show the latest twenty runs of the selected pipeline: status, input/output counts and the bounded failure message, with loading, empty and failed-request states.

**Hints.** The API exists: `GET /api/v1/pipelines/{id}/runs?limit=&offset=` (`app/api.py:486-514`), newest first, `pipelines:read`. The workspace already prevents out-of-order responses by disabling every control while `pending` is true (`app/web/app.js:38-56`); decide whether to rely on that or to tag each request and ignore stale responses.

**Check.** API side, which you can assert in a test before touching the browser: after one event with `"elapsed":"unknown"` through a `logs_to_metric` pipeline, the response is `{"accepted":1,"skipped":0,"derived_metrics":0}` and the newest run has `status: "failed"`, `stats.failed_open: true`, and an `error_message` that does not contain `unknown`. Browser side (manual, against a learning database): a pipeline with no runs shows an empty state, not an error; stopping the server and refreshing shows a request failure, not "No runs yet"; the failed run renders its message as text.

## 6. Three editors, and a design note on nested merges

**Goal.** Prove that reviewing a conflict does not grant a lasting right to overwrite, then design (do not build) panel-level merging.

**Hints.** The browser's reviewed merge adopts the latest server version as its new base (`#resolve` handler, `app/web/app.js:177-185`). The server only ever compares one header with one row (`app/crud.py:109`).

**Check.** Write `test_three_editors`: create "Ops" (v1); editor A PUTs with `"v1"` and gets version 2; editor B PUTs with `"v1"` and gets 409; B GETs and sees `ETag: "v2"`; editor C PUTs with `"v2"` and gets version 3; B's reviewed PUT with `"v2"` gets 409; the stored name is C's. All of that passes against today's code. Then write a half-page design note on panel identity, deletion versus edit, reordering, and conflicting changes to one panel's query. Ground it in the fact shown in [03](03-WORKED-CHANGE.md): panels are deleted and re-inserted on every save, so their database IDs are not stable identities today.

## 7. Introduce cursor pagination for saved queries

**Goal.** An optional `after_id` cursor on `GET /api/v1/saved-queries` that keeps the module restriction (`app/crud.py:196-204`).

**Hints.** Decide whether the cursor is an opaque string or a validated integer and what happens if the record it names was deleted (for a keyset on `id > after_id`, nothing special does). Return a next cursor only when another page may exist. Keep `offset` working for existing clients.

**Check.** A test that reads page 1 (limit 2), inserts a new saved query, then reads page 2 with your cursor must see no duplicate and no gap among the rows that existed at page 1, and a caller with only `logs:read` must never receive a `metrics` query through the cursor. Do not claim snapshot semantics in your PR; the new row may or may not appear depending on its ID.

## 8. Model a durable background task

**Goal.** Design a report-export job with `pending`, `running`, `completed`, `failed` and `uncertain` states, modelled on the notification outbox.

**Hints.** Mirror `deliver_one` (`app/services/notification_outbox.py:70-106`): a conditional claim that commits before the side effect, and a second conditional update that refuses to overwrite a state it did not expect. Decide what a crash after writing the file but before recording success leaves behind, and how an operator finds it.

**Check.** Use a fake exporter and a temporary directory. Pattern your test on `test_queued_delivery_is_durable_and_claimed_once` (`tests/test_notification_outbox.py:91`): the second claim of the same job must raise, and the fake exporter must have been called exactly once.

## 9. Explain an alert that fires again inside its dedupe window

**Goal.** Explain from the code why a second evaluation is deduplicated but a third, after one more log arrives, is not, and decide whether that is the behaviour you want.

**Hints.** Read the fingerprint in `dispatch_notifications` (`app/services/alerts.py:95-97`) and the window check (`:102-107`). Note that the evaluation reads, then `dispatch_notifications` writes and commits (`:131`), with no `BEGIN IMMEDIATE` in between.

**Check.** With one log in the window and a logs alert (`operator: "gt"`, `threshold: 0`, a `local` notification), the first `POST /api/v1/alerts/{id}/test` returns `deduped: false`, the second returns `deduped: true`, and after ingesting one more log the third returns `deduped: false` with `evaluation.value == 2`. Write down what an on-call engineer would see if logs arrive every few seconds during an incident, and one change that would make "same incident" the dedupe key instead of "same value".

## 10. Prepare a reviewable engineering change

Choose one implemented exercise and write a PR description with the user-visible problem, resulting behavior, compatibility impact, validation and limitations. Include one concrete before/after request and response. Keep the PR small enough that a reviewer can hold the whole invariant in mind.

**Check.** Someone else can reproduce your "before" from the description alone, and every test you name exists in your branch. Then defend one alternative you rejected: server-side versus browser filtering, rejecting versus silently overwriting stale writes, or recording `uncertain` versus `failed`. Compare with [Solutions and review](06-SOLUTIONS-AND-REVIEW.md) only after attempting the work.
