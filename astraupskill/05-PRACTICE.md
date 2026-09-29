# Practice: move from guided edits to independent design

Complete each task in a small branch or a separate copy of the project. Keep the learning database separate from any existing application data. Before writing code, record the invariant you will preserve and one example that would break a naive implementation. The tasks below are exercises; they are not claims about features already implemented.

## 1. Explain a saved query without changing code

Create a saved logs query named “Checkout errors” with text `SELECT message FROM log_events WHERE level = 'error'`. Trace the browser request through the schema, permission check, model and audit entry. Explain why the saved query stores text but does not execute it during creation.

Next, create a token with only `logs:read` using the API reference and try to create another saved query. Predict the status before sending it. Your deliverable is a short explanation of why a reader can inspect a query but cannot persist one, plus the exact existing test that supports your explanation.

## 2. Add a useful bounded filter

Add a dashboard-name substring filter to the list endpoint and a corresponding browser control. Decide how empty input behaves and choose a reasonable maximum length. Apply filtering before the count, offset and limit. Reset pagination when the filter changes.

Acceptance examples: a matching dashboard after twenty nonmatching dashboards still appears on the first filtered page; `X-Total-Count` reflects the filtered set; another organization's matching name remains invisible; a name containing markup renders as text. Avoid a test that asserts only the generated SQL string. Check returned records and counts.

## 3. Extend a pipeline safely

Design a `lowercase_field` step that normalizes one attribute or metric label. Specify behavior for an absent field, a null value and a non-string value. Add the step to contract validation and transformation. Preserve the source item when transformation fails according to the existing whole-batch fail-open policy.

Example input: `{"attributes":{"environment":"PROD"}}`. Example output: `{"attributes":{"environment":"prod"}}`. Do not mutate the original input dictionary. Add a test where the first item transforms successfully but a later item violates your type policy; prove that no partial transformed batch or derived metric escapes.

## 4. Add a read-only execution history panel

The API already exposes pipeline runs. Add a browser panel that shows the latest twenty runs, including status, input/output counts and a bounded failure explanation. Provide loading, empty and failed-request states. Use the existing pagination parameters for older history.

Acceptance examples: selecting a pipeline with no runs shows a meaningful empty state; a failed run is readable without displaying raw event values; changing resources while a request is pending cannot place one pipeline's history under another pipeline's name. Decide whether to disable navigation or cancel/ignore an outdated request, and explain your choice.

## 5. Improve the concurrency experience

Write a test with three editors. Editor A saves, Editor B reviews a conflict, then Editor C saves before B submits the reviewed merge. B's final save must still be rejected. The review step must not grant a permanent right to overwrite future changes.

Then consider nested JSON merging for dashboard panels. Do not implement it immediately. Write a design note describing panel identity, deletion versus editing, ordering changes and conflicting changes to one query. Explain why the current whole-field comparison is conservative and what additional semantics a deeper merge would require.

## 6. Introduce cursor pagination

Design an optional `after_id` cursor for saved queries. Preserve existing organization and module permissions. Specify whether a cursor is an opaque encoded value or a validated integer, and define behavior when the referenced record was deleted. The response should provide the next cursor only when another page may exist.

Test insertions between page reads and explain which duplicates or omissions your design prevents. Do not claim that cursor pagination provides a snapshot of a changing database unless you actually implement snapshot semantics. Keep offset pagination available until you can explain compatibility for existing clients.

## 7. Model a durable background task

Study the notification outbox before adding a job. Sketch a report-export task with states `pending`, `running`, `completed`, `failed` and `uncertain` where appropriate. Identify the claim operation, the database transaction boundary and the external side effect. Decide how the application handles a process crash after writing a file but before recording success.

Your first implementation should use a fake exporter and a fresh temporary directory. Prove that two workers cannot both claim one pending task. An idempotency key or immutable output identifier may help, but explain its scope and retention rather than adding an arbitrary UUID and assuming the problem is solved.

## 8. Prepare a reviewable engineering change

Choose one implemented exercise and write a PR description with the user-visible problem, resulting behavior, compatibility impact, validation and limitations. Include one concrete before/after example. Keep the PR small enough that a reviewer can understand the whole invariant.

A useful self-assessment is whether you can defend an alternative design. For example: why use a server-side filter rather than filtering the current browser page, why reject stale writes rather than silently overwrite, and why record an uncertain webhook outcome rather than label every timeout as a definite failure? Compare your reasoning with [Solutions and review](06-SOLUTIONS-AND-REVIEW.md) after attempting the work.
