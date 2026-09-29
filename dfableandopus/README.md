# Job-readiness pack: E14 observability platform

The `astraupskill/` course next door teaches how this service works. This folder turns it into interview material for CRUD and back-end web roles.

## The one-paragraph pitch

E14 is a local, multi-organization observability application: a FastAPI service over SQLite where you configure streams, dashboards, alerts, pipelines and saved queries, then ingest and inspect logs, metrics and traces. I hardened it from a tutorial-grade CRUD app into one that enforces real invariants: every record is reachable only through a tenant-scoped lookup; unknown request fields are refused rather than ignored; every mutating request must present the version it saw as an `If-Match` header, answered with 428 when absent, 400 when malformed and 409 when stale; ingestion deduplicates before transforming inside one transaction so a failed transform leaves no derived metric; the SQL query surface runs behind an authorizer callback with row, byte and time budgets; and alert notifications go through a durable outbox with a claim step, an explicit `uncertain` terminal state and no automatic retry. The Python suite is 62 test functions collecting 106 cases, and a Chromium harness drives two real browser tabs through the stale-write conflict end to end.

## This is a Python project. Frame it that way.

It is FastAPI, SQLAlchemy 2 and Pydantic. Most CRUD interviews you are preparing for will be Node/TypeScript or ASP.NET Core, so the answers here are written the way you should say them out loud: **what this service does, then the named equivalent on the interviewer's stack**. Every invariant already has that mapping in [astraupskill/08-TRANSLATION.md](../astraupskill/08-TRANSLATION.md), which pairs `scoped_record()` with a Prisma `where: { id, organizationId }` and an EF Core `HasQueryFilter`, and SQLAlchemy's `version_id_col` with a conditional `updateMany` or a `[ConcurrencyCheck]` column. Read that chapter before any interview; the questions here assume it.

The honest framing in a room: "I built this on FastAPI and SQLAlchemy, but the decisions are stack-independent. The version predicate is the same predicate in EF Core; what changes is who increments the column."

## Two-week route

- Days 1-2: `01-INTERVIEW-QUESTIONS.md` screening group, with `app/crud.py` open.
- Days 3-5: the deep-dive group. One subsystem per sitting: revisions, ingestion transactions, the outbox.
- Days 6-7: `03-CODE-READING-DRILL.md`, answers closed.
- Days 8-9: rehearse `02-STORIES-AND-RESUME.md` aloud, and re-read `08-TRANSLATION.md` after each story so the .NET sentence is ready.
- Days 10-12: `04-TAKE-HOME.md` against the real suite.
- Day 13: `05-SYSTEM-DESIGN-FOLLOWUPS.md` on a whiteboard.
- Daily: `06-FLASHCARDS.md`.

## Files

- [01-INTERVIEW-QUESTIONS.md](01-INTERVIEW-QUESTIONS.md)
- [02-STORIES-AND-RESUME.md](02-STORIES-AND-RESUME.md)
- [03-CODE-READING-DRILL.md](03-CODE-READING-DRILL.md)
- [04-TAKE-HOME.md](04-TAKE-HOME.md)
- [05-SYSTEM-DESIGN-FOLLOWUPS.md](05-SYSTEM-DESIGN-FOLLOWUPS.md)
- [06-FLASHCARDS.md](06-FLASHCARDS.md)

Before running anything, set `OBS_DATA_DIR` to a separate learning database, and check that no `OBS_DATABASE_URL` is set in your shell, because it overrides `OBS_DATA_DIR`.
