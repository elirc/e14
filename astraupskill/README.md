# E14: from CRUD forms to reliable telemetry workflows

E14 is a local, multi-organization observability application. You configure streams, dashboards, alerts, pipelines and saved queries, then ingest and inspect logs, metrics and traces. The subject matter is observability, but the engineering skills transfer directly to inventory systems, support tools, internal dashboards and other CRUD applications.

The current implementation adds a browser workspace, complete CRUD for five configuration resources, strict request contracts, optimistic concurrency, explicit database migration, transactional ingestion, bounded queries and a durable notification outbox. It retains the original application domain. The browser edits dashboard configuration; it does not implement a chart rendering engine. Pipeline schedules are stored metadata, not a running scheduler.

## Prerequisites and pacing

**Prerequisites:** Python 3.13; a virtual environment (`python -m venv .venv`) and an editable install (`pip install -e .`, which makes `app` importable from anywhere in the tree); basic SQL; the status codes 400/404/409/428.

**Pacing:** map + concepts (02, then 02b before practice 3) about 3 h; the worked change about 3 h with the app running; one evening per practice exercise; the trace lab 2 h.

**Not your stack?** [08-TRANSLATION.md](08-TRANSLATION.md) maps every invariant here to Express/Prisma and ASP.NET/EF Core.

## Start with a separate learning database

Use Python 3.13 or newer. From this project's directory in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[dev]"
$env:OBS_DATA_DIR = Join-Path $PWD 'learning-data'
.\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000`. Expand the first-run section, check “Create the first organization”, and choose your own email and password. The first organization is created once per database. Later visits use the ordinary login form. The token stays in the tab's memory, so a page reload requires login again. This deliberately makes the authentication lifecycle visible while avoiding browser storage of bearer tokens.

An existing `OBS_DATABASE_URL` shell variable overrides `OBS_DATA_DIR`. Unset it or explicitly point it at the separate learning database before starting. `.env.example` documents settings but is not loaded automatically.

If you have an existing database, do not replace or delete it to get past a startup error. Stop every process using it, make a private backup, and follow the explicit migration walkthrough in [Testing and debugging](04-TESTING-AND-DEBUGGING.md). The migration checks for inconsistent references and duplicate deduplication keys; it refuses to choose which historical row to discard.

## Work through the course in order

1. [Codebase map](01-CODEBASE-MAP.md): connect each file to a request's responsibility.
2. [Core concepts](02-CONCEPTS.md): understand tenant scope, authorization, validation, transactions and concurrency. [Part two](02b-CONCEPTS-BEFORE-PRACTICE-3.md) (retries, query budgets, delivery) comes before practice exercise 3.
3. [Worked change](03-WORKED-CHANGE.md): trace a real dashboard edit and a competing editor.
4. [Testing and debugging](04-TESTING-AND-DEBUGGING.md): reproduce failures with disposable databases.
5. [Practice](05-PRACTICE.md): ten exercises, each with a Goal, hints and a Check that was run against this code.
6. [Solutions and review](06-SOLUTIONS-AND-REVIEW.md): verified reference patches, plus senior-review findings on the current code.
7. [Trace lab](07-TRACE-LAB.md): follow telemetry across ingestion, transformation and querying.
8. [Translation](08-TRANSLATION.md): the same invariants on Express/Prisma and ASP.NET/EF Core.
9. [Verification](VERIFICATION.md): understand what the recorded checks establish and where they stop.

Your first two sessions are the two predict-then-run experiments at the top of [07-TRACE-LAB.md](07-TRACE-LAB.md).


Progress toward mid-level competence by explaining failure paths, not merely demonstrating successful clicks. Keep a short engineering notebook: what invariant must hold, what example breaks the naive implementation, which layer enforces the invariant, and which test proves it. A useful final artifact is a small PR that changes one behavior, includes a focused regression test, and explains compatibility with existing data.

The original tutorial material remains under [docs/onboarding](../docs/onboarding/01-reading-order.md), with exact pre-change text preserved under [docs/original](../docs/original/README.md.txt). Treat it as historical context when behavior differs from this course.
