# Compare decisions, not just finished code

Use this guide after attempting [the practice tasks](05-PRACTICE.md). The examples describe implementation approaches and review questions. They do not mean every proposed exercise has already been added to E14. A good solution preserves existing invariants while making the requested behavior easier to understand.

## A list filter belongs before counting and pagination

A correct dashboard filter starts with the organization-scoped query, adds the filter, derives the total from that filtered query, then applies ordering, offset and limit. The important relationship is:

```text
organization scope
    → validated filter
    → filtered total
    → stable ordering
    → requested page
```

Fetching twenty rows and filtering afterward produces incomplete pages and may miss every matching row. Filtering only in the browser cannot discover records that were never loaded. The regression fixture should place a match after enough nonmatching rows that the naive implementation would exclude it.

If you use SQL `LIKE`, decide whether `%` and `_` are wildcards or literal user characters. Parameter binding prevents SQL syntax injection but does not automatically escape wildcard semantics. Document the behavior and include an example in the test. A reviewer should not have to guess whether searching for `100%` means a literal percentage or a pattern.

## A transformation must have an explicit failure policy

For a `lowercase_field` step, one reasonable policy is: absent field leaves the item unchanged; string values are lowercased; null and non-string values reject that pipeline's batch. Another reasonable policy is to leave every non-string unchanged. Choose based on the pipeline's purpose and explain the tradeoff.

The existing transformation boundary works on copies. Derived metrics are accumulated for one pipeline and appended to the accepted collection only after the whole batch succeeds. Your new step must preserve that structure. Catching an exception after mutating the input list would violate the fail-open promise because the supposedly original batch would already contain partial edits.

Review both schema and runtime handling. Configuration validation can reject an unsupported step name before storage, but it cannot prove that every future incoming attribute will have the expected type. The runtime boundary still needs validation and a bounded, non-sensitive error explanation.

## A history panel needs request ownership

Suppose a user selects Pipeline A, starts loading history, then selects Pipeline B before the response arrives. If A's response is written into the current panel without checking ownership, the UI displays the wrong history under B's title. Disabling navigation while a request runs is the current workspace's simple approach. Cancellation plus a request-generation check is another option when responsiveness matters.

Whichever approach you choose, test the delayed-response case deliberately. Do not rely on fast local requests to hide the race. Show an empty state only after a successful empty response; do not present a network failure as “No runs yet”. A failed request and an empty result are different facts.

## Three-way merging still requires a final version check

Reviewing a conflict does not lock the record for the reviewer. The user may take several minutes to decide. A third editor can commit during that time. The final request must use the revision associated with the reviewed server state and may itself receive another 409.

For nested JSON, identity comes before merge logic. Consider two editors changing a dashboard panel array. Matching panels by array position fails when one editor reorders them. Matching by title fails when titles are duplicated or renamed. A deep merge needs stable panel identities and policies for deletion versus modification, ordering and nested query changes. The current whole-field choice avoids pretending these semantics have been solved.

## Outbox claims must be conditional

This pattern is unsafe:

```text
read pending item
send external request
mark sent
```

Two workers can both read “pending” and send twice. E14 first updates the item only if its status is still pending, commits that claim, then performs the external operation. A second worker cannot claim an item already marked sending. The status transition is the concurrency guard, not the fact that one worker happened to read first.

A process crash after claiming may leave “sending”. A timeout after transmitting may leave “uncertain”. Neither state is silently reset to pending. A later recovery tool would need an explicit operator workflow and possibly receiver-side idempotency. Replaying an uncertain delivery without that investigation can duplicate a real side effect.

The [outbox tests](../tests/test_notification_outbox.py) use fake senders and mocked DNS. They prove the application's state and validation behavior without sending messages to external services. A passing fake-sender test is not evidence that a particular provider's live endpoint accepts the payload.

## A mid-level review checklist

For a proposed CRUD change, answer these questions in connected prose:

- Which user action changes, and what does success look like?
- Which values come from untrusted input, and where are they validated?
- Which organization and permission checks apply, including changes of module or ownership?
- Which writes must commit together, and what happens after a failure halfway through?
- What happens if two requests race or a response is lost?
- How does the change affect existing data and existing clients?
- Which test would fail if the naive bug returned?

Review scope as carefully as correctness. A small filter should not trigger an unrelated framework rewrite. A new database column needs an explicit migration, but an existing-field filter usually does not. A learning document should explain the implemented behavior separately from future exercises. The strongest submission is one a teammate can review, reproduce and safely extend without knowing the conversation that produced it.

Use [the codebase map](01-CODEBASE-MAP.md) to locate responsibilities and [the verification record](VERIFICATION.md) to understand current evidence. When your own change alters a tested boundary, rerun the affected checks and update your notes with actual results rather than copying an old passing count.
