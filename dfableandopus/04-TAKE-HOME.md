# Take-home: bounded description filter with a stable total

Budget: 3 to 4 hours, in this repository.

## Setup

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[dev]"
$env:OBS_DATA_DIR = Join-Path $PWD 'learning-data'
```

Unset `OBS_DATABASE_URL` if your shell has it; it overrides `OBS_DATA_DIR` and will point the app at your real database.

## The assignment

Add a **server-side substring filter** to the dashboard list endpoint, and extend it to a second, harder case: filtering saved queries by module *and* substring, where module permissions already restrict what the caller may see.

This is deliberately the exercise the course sketches at the end of `astraupskill/03-WORKED-CHANGE.md`, taken further. What is being assessed is whether you can add a filter without breaking the two properties the list endpoint already guarantees.

### Part 1: dashboards

`GET /api/v1/dashboards?contains=<text>` returns only dashboards whose `description` contains the text.

Acceptance criteria:

1. **Contract first.** Write the contract in `NOTES.md` before you code: case sensitivity, maximum length, what an empty string means, what a missing parameter means, and what happens to a dashboard whose description is `NULL`. The `description` column is `Mapped[str | None]` and nullable (`app/models.py:182`), so the null case is real and you must decide it, not discover it.
2. **Bounded input.** Declare the parameter the way the existing ones are declared, as a FastAPI `Query(...)` with an explicit maximum length, alongside `limit: int = Query(20, ge=1, le=100)` and `offset: int = Query(0, ge=0, le=10000)` at `app/crud.py:186-187`. An unbounded `LIKE` pattern is a resource budget hole.
3. **Filter before counting.** `X-Total-Count` is computed at `app/crud.py:205-206` from a subquery of the same `select`, before `offset` and `limit` are applied at `app/crud.py:208`. Your filter must go into that same `query` object so the header and the rows describe one set. A submission that filters the returned page in Python has failed this criterion even if the tests pass.
4. **Tenancy unchanged.** The organization predicate at `app/crud.py:191-193` stays first and stays unconditional.
5. **No new column.** The filter uses an existing field. Adding a denormalised column for it is an automatic fail.

### Part 2: saved queries

`GET /api/v1/saved-queries?contains=<text>` does the same against `name`, and must compose correctly with the module filter that already exists.

Saved queries are the resource with no fixed permission. The list route computes the modules the caller may read and adds `SavedQuery.module.in_(modules)` to the query, raising 403 when the list is empty (`app/crud.py:196-204`). Your filter must be added such that a caller with only `logs:read` who searches for text matching a `metrics` saved query gets nothing, and `X-Total-Count` reports zero rather than the unfiltered count.

### Tests you must write

Add them to `tests/test_crud.py`, inside the existing test module, using the `workspace` fixture that the other tests use (see `tests/test_crud.py:112`, `test_stable_pagination_and_duplicate_conflict`, for the pattern).

At minimum:

- A match found on a row that is **not** on the first page without the filter. The existing course text names why: this is the ordering mistake that originally affected log search, where filtering after the limit silently hides later matches. Seed at least 25 dashboards so the default `limit` of 20 is exceeded.
- `X-Total-Count` equals the number of matching rows, not the number of rows on the page and not the unfiltered total.
- A `NULL` description behaves as the contract you wrote says it does.
- A missing parameter returns the same results as before your change.
- An over-length `contains` value is rejected at parameter validation (expect 422, not 400; the existing tests will show you the shape).
- Cross-tenant: a dashboard in another organization whose description matches is not returned. Model it on `tests/test_crud.py:95`.
- Part 2: a caller restricted to one module does not see a matching saved query in another module, and the total reflects that.

### Commands

```powershell
python -m pytest -q
python -m pytest -q tests/test_crud.py
python -m ruff check app tests scripts
python -m ruff format --check app tests scripts
```

The full suite is 62 test functions collecting 106 cases. Run `tests/test_crud.py` while you work and the full suite before you submit. Do not run the browser harness unless you want to; if you do, use a new output directory: `python scripts/check_browser.py --output browser-results-mine`.

## What to submit

- A branch with your commits.
- `NOTES.md`: the contract from criterion 1, the decision you made about `NULL`, how you composed the two saved-query predicates, and anything you chose not to do.
- The output of the four commands.

## Grading rubric

| Criterion | Strong | Weak |
|---|---|---|
| Contract before code | `NOTES.md` states case sensitivity, bound, empty-vs-missing and the `NULL` decision, and the code matches it | The behaviour is whatever the ORM happened to do; `NULL` handling discovered by a failing test |
| Filter placement | Added to the `select` before the count subquery, so `X-Total-Count` and the rows agree | Applied after `.all()`, or applied to the query but the count computed from the unfiltered one |
| Input bounds | `Query(None, max_length=...)` with a stated reason | Unbounded string interpolated into a `LIKE` pattern |
| Permission composition (part 2) | Module restriction and substring are both predicates on one query; an empty module list still raises 403 before any filtering | Substring applied first, module filter applied to the page, or the 403 path lost |
| Tenancy | Organization predicate untouched and still first; a cross-tenant test exists | Filter added in a way that drops or reorders the organization predicate |
| Tests | A match beyond the first page; the count assertion; the null case; the cross-tenant case | Only a happy-path match on a three-row fixture, which cannot distinguish filter-before from filter-after |
| Honesty | Notes that offset pagination still is not a snapshot and that the filter does not change that | Claims "stable filtered pagination" |

## Reviewer's notes

What gets opened first, in this order:

1. **The fixture size in your new tests.** Three rows and a `limit` of 20 cannot tell filter-before-pagination from filter-after, so a small fixture means the central property is untested no matter what the assertion says. This is the first thing checked and it decides most of the outcome.
2. **Whether `X-Total-Count` was asserted at all.** It is the header that makes the bug visible to a user, and it is the one people forget.
3. **Where the predicate landed.** `app/crud.py:191` builds `query`; `app/crud.py:205` counts a subquery of it; `app/crud.py:208` orders, offsets and limits it. There is exactly one correct place and the diff shows it immediately.
4. **The saved-query composition.** This is the part that separates a mid-level submission. The permission-derived `in_` predicate and the substring predicate must both be on the query, and the 403 for a caller with no telemetry read permission must still be raised before anything else happens.
5. **`NOTES.md` for what you decided about `NULL`.** Either answer is defensible. Not having noticed is not.
6. **Ruff last.** Formatting failures are cheap to fix and say nothing about the engineering, but a submission that did not run the two ruff commands listed in `astraupskill/VERIFICATION.md` did not read the verification doc.
