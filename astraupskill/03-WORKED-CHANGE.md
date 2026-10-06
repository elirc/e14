# Worked example: a dashboard edit that survives a competing editor

The implemented dashboard workflow is a useful example of a change spanning browser state, an HTTP contract, authorization, persistence and tests. Follow the behavior before reading every implementation detail. You should be able to explain the feature to someone who has never used FastAPI.

## Establish a concrete starting state

Create a dashboard called “Checkout health” with description “Initial runbook”. The browser sends the editable fields to `POST /api/v1/dashboards`. The server returns an ID and version 1. The list and detail views both expose the version; it is not a secret and it is not an authorization token.

The create handler, `create_record` in [app/crud.py](../app/crud.py) (`:223-248`), performs these steps:

1. Require dashboard write permission (`:229`).
2. Begin the SQLite write transaction and validate references (`:230-231`).
3. Construct a dashboard belonging to the principal's organization, recording `created_by` (`:232-234`).
4. Apply only the resource's declared editable fields and rebuild its panels (`apply_values`, `:170-177`).
5. Flush to obtain the new ID, add an audit entry, and commit (`:236-246`).
6. Return the serialized record and its ETag (`:247-248`).

Observe that the audit entry uses the accepted record ID. It belongs to the same transaction. If a uniqueness constraint rejects the dashboard name, neither a dashboard nor a successful-create audit entry should remain.

## Follow an ordinary edit

The browser retains the loaded values as `base` and displays editable controls. Editing a control changes the draft, not the server record. Clicking Save reads the form, constructs a PUT body and sends `If-Match: "v1"`.

This is the update handler, verbatim (`app/crud.py:258-279`, after the signature):

```python
        db.execute(text("BEGIN IMMEDIATE"))
        record = scoped_record(db, principal, resource, record_id)
        permit(principal, resource.permission or record.module, "write")
        if resource.model is SavedQuery:
            permit(principal, payload.module, "write")
        check_revision(record, if_match)
        validate_references(db, principal, resource, payload, record)
        apply_values(resource, record, payload)
        # Advance even for equal-value writes and panel-only edits. SQLAlchemy's
        # version predicate also detects a competing commit after our read.
        record.version += 1
        write_audit_log(
            db,
            principal.organization_id,
            principal.user_id,
            resource.path + ".update",
            resource.path,
            str(record.id),
        )
        db.commit()
        response.headers["ETag"] = f'"v{record.version}"'
        return serialize(resource, record)
```

Read the order: the write lock comes first, so the load, the permission decision and the revision comparison all happen inside the transaction that will write. The version is incremented even when the values are equal; panel-only changes also advance the dashboard's version.

Here are the write statements this handler actually sends to SQLite when Tab A renames "Ops" to "Ops2" and replaces its one panel, captured with a SQLAlchemy `before_cursor_execute` listener:

```text
BEGIN IMMEDIATE
INSERT INTO audit_logs (organization_id, actor_user_id, action, resource_type, resource_id, details, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)
UPDATE dashboards SET version=?, name=?, updated_at=? WHERE dashboards.id = ? AND dashboards.version = ?   -- params (2, 'Ops2', …, 1, 1)
INSERT INTO dashboard_panels (dashboard_id, title, panel_type, position, "query", visualization) VALUES (?, ?, ?, ?, ?, ?)
DELETE FROM dashboard_panels WHERE dashboard_panels.id = ?
```

Three things to notice. Only changed columns appear in `SET`: `description` was not edited, so it is absent. `AND dashboards.version = ?` carries the old version (1) because of `version_id_col` (`app/models.py:178-179`); if zero rows match, SQLAlchemy raises `StaleDataError` and `app/errors.py:29-36` answers 409 with the same message as `check_revision`. And panels are replaced, not diffed: `apply_values` clears and re-adds them (`app/crud.py:174-177`), which is why panel identity matters in practice exercise 6.

After success, the browser replaces both the selected record and its base values with the accepted response. It refreshes the list and shows “Record saved”. This distinction matters: clearing dirty state before the response arrives would falsely tell the user an unaccepted draft was saved.

## Reproduce the conflict

Open a second tab and sign into the same organization. Both tabs load version 1. Tab A changes the dashboard name to “Checkout production” and saves version 2. Tab B changes the name to “Checkout staging” and adds a new description, then tries to save with version 1.

Tab B receives 409. The server still contains Tab A's name. Tab B's draft remains visible. The browser fetches the latest record and computes a field-level three-way merge:

| Field | Base | Tab B draft | Latest server | Decision |
| --- | --- | --- | --- | --- |
| name | Checkout health | Checkout staging | Checkout production | Ask the user |
| description | Initial runbook | Staging runbook | Initial runbook | Keep Tab B's change |
| layout | `{}` | `{}` | `{}` | Keep current value |

Read `reviewConflict()` in [app/web/app.js](../app/web/app.js) (`:155-176`). The algorithm first checks whether the draft equals the base. If so, the user did not change that field and the latest value wins. If the latest value equals the base, only the user changed it and the draft wins. If both editors independently arrived at the same value, that shared value is accepted. Everything else requires a choice.

The “Apply reviewed merge to form” button does not save immediately. It updates the form and its expected server revision, then asks the user to review and save. Another editor can still commit between review and save, so the next PUT is revision-protected as well.

## Read the evidence at two levels

[tests/test_crud.py](../tests/test_crud.py) verifies create, detail, update, stale update, stale delete, final delete and audit behavior across all five resources (`test_full_crud_requires_current_revision_and_audits`, `:64`, parametrized five ways). It also checks that panel-only edits advance a dashboard revision (`:190`) and that cross-organization IDs cannot be read, changed or deleted (`:95`).

[scripts/check_browser.py](../scripts/check_browser.py) runs two actual Chromium tabs against a real local FastAPI server and a fresh SQLite database. It verifies that Tab B's draft remains visible, checks the database-backed API still contains Tab A's accepted value, selects an explicit conflict resolution, and verifies the resulting version and fields. A test that mocked every server response would not establish the same end-to-end behavior.

## Make a small extension yourself

The natural next change is a bounded substring filter on the dashboard list. It is practice exercise 2, with a verified reference solution in [06](06-SOLUTIONS-AND-REVIEW.md). Before you start it, explain one limitation of what exists: offset pagination is deterministic by ID for a stable dataset (`order_by(resource.model.id)`, `app/crud.py:208`), but records move between pages when other users create or delete rows. Cursor pagination is practice exercise 7, not a guarantee of this implementation.
