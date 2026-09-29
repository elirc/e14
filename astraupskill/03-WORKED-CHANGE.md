# Worked example: a dashboard edit that survives a competing editor

The implemented dashboard workflow is a useful example of a change spanning browser state, an HTTP contract, authorization, persistence and tests. Follow the behavior before reading every implementation detail. You should be able to explain the feature to someone who has never used FastAPI.

## Establish a concrete starting state

Create a dashboard called “Checkout health” with description “Initial runbook”. The browser sends the editable fields to `POST /api/v1/dashboards`. The server returns an ID and version 1. The list and detail views both expose the version; it is not a secret and it is not an authorization token.

The create handler in [app/crud.py](../app/crud.py) performs these steps:

1. Require dashboard write permission.
2. Begin the SQLite write transaction and validate references.
3. Construct a dashboard belonging to the principal's organization.
4. Apply only the resource's declared editable fields and construct its panels.
5. Flush to obtain the new ID, add an audit entry, and commit.
6. Return the serialized record and its ETag.

Observe that the audit entry uses the accepted record ID. It belongs to the same transaction. If a uniqueness constraint rejects the dashboard name, neither a dashboard nor a successful-create audit entry should remain.

## Follow an ordinary edit

The browser retains the loaded values as `base` and displays editable controls. Editing a control changes the draft, not the server record. Clicking Save reads the form, constructs a PUT body and sends `If-Match: "v1"`.

The update handler loads the row using ID and organization. `check_revision()` compares the header with the current row version. Only after that comparison does it apply the new values. It increments the version even if the values are equal; panel-only changes also advance the dashboard's version.

The database update includes the old version. Conceptually, it resembles:

```sql
UPDATE dashboards
SET name = :name, description = :description, version = :next_version
WHERE id = :id AND version = :expected_version;
```

This is an explanation of the version predicate, not literal application SQL. The actual ORM operation also manages timestamps and related panels. The model's SQLAlchemy configuration ensures that a stale instance does not silently overwrite another commit.

After success, the browser replaces both the selected record and its base values with the accepted response. It refreshes the list and shows “Record saved”. This distinction matters: clearing dirty state before the response arrives would falsely tell the user an unaccepted draft was saved.

## Reproduce the conflict

Open a second tab and sign into the same organization. Both tabs load version 1. Tab A changes the dashboard name to “Checkout production” and saves version 2. Tab B changes the name to “Checkout staging” and adds a new description, then tries to save with version 1.

Tab B receives 409. The server still contains Tab A's name. Tab B's draft remains visible. The browser fetches the latest record and computes a field-level three-way merge:

| Field | Base | Tab B draft | Latest server | Decision |
| --- | --- | --- | --- | --- |
| name | Checkout health | Checkout staging | Checkout production | Ask the user |
| description | Initial runbook | Staging runbook | Initial runbook | Keep Tab B's change |
| layout | `{}` | `{}` | `{}` | Keep current value |

Read `reviewConflict()` in [app/web/app.js](../app/web/app.js). The algorithm first checks whether the draft equals the base. If so, the user did not change that field and the latest value wins. If the latest value equals the base, only the user changed it and the draft wins. If both editors independently arrived at the same value, that shared value is accepted. Everything else requires a choice.

The “Apply reviewed merge to form” button does not save immediately. It updates the form and its expected server revision, then asks the user to review and save. Another editor can still commit between review and save, so the next PUT is revision-protected as well.

## Read the evidence at two levels

[tests/test_crud.py](../tests/test_crud.py) verifies create, detail, update, stale update, stale delete, final delete and audit behavior across all five resources. It also checks that panel-only edits advance a dashboard revision and that cross-organization IDs cannot be read or changed.

[scripts/check_browser.py](../scripts/check_browser.py) runs two actual Chromium tabs against a real local FastAPI server and a fresh SQLite database. It verifies that Tab B's draft remains visible, checks the database-backed API still contains Tab A's accepted value, selects an explicit conflict resolution, and verifies the resulting version and fields. A test that mocked every server response would not establish the same end-to-end behavior.

## Make a small extension yourself

Add a “description contains” filter to the dashboard list. First define its contract: case-sensitive or insensitive, maximum length, whether empty means no filter, how it interacts with pagination, and whether `X-Total-Count` counts filtered rows. Then implement it in the query before offset and limit. Add tests with an early nonmatching row and a later matching row; this catches the same ordering mistake that originally affected log search.

Do not add a database column for a filter that uses an existing field. Do not fetch every dashboard into the browser and filter there while claiming server pagination. A useful PR description would say: “Dashboard lists can be narrowed by a bounded description substring. Filtering occurs before counting and pagination, so page totals and records describe the same set.” Include the regression scenario and the focused tests you ran.

Finally, explain a limitation: offset pagination is deterministic by ID for a stable dataset, but records may move between pages when other users create or delete rows. Cursor pagination is a possible later exercise, not a guarantee of this implementation.
