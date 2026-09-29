> Historical onboarding note: this describes the original MVP. Read the [current learning course](../../../../../astraupskill/README.md) for the revised CRUD, authorization, migration and transaction behavior. Exact original text is preserved under `docs/original/`.

# `app/services/auth.py`

## What This File Is For

This file contains the main identity-and-tenant lifecycle service logic.

In plain language:
- It bootstraps the very first organization.
- It creates later organizations and their first admin users.
- It logs users in.
- It creates users and tokens inside an organization.
- It revokes tokens.

This is a domain service file centered on auth-related business rules, not just crypto helpers.

## Why This File Matters

This file matters because it explains how the system establishes trust and tenant boundaries at the product level.

Broader concepts this file teaches:
- one-time bootstrap flows
- membership-based authorization models
- safe token issuance
- where audit logging belongs in admin actions

## Key Exports / Main Units

- `bootstrap_platform(...)`
  Allows the first organization to be created only when the system is empty.

- `create_organization(...)`
  Creates an organization, its first admin user, default streams, an admin token, and an audit record.

- `login_user(...)`
  Validates credentials, checks org membership, and issues a new token.

- `create_user_in_org(...)`
  Adds a new user and membership to the current principal’s organization.

- `create_token_for_org(...)`
  Issues a new token within an organization and records an audit log.

- `revoke_token(...)`
  Marks a token inactive if it belongs to the caller’s organization.

## How It Works

The file starts with the bootstrap path, which is special because it depends on global system state:

`bootstrap_platform`:
1. Count organizations.
2. If any already exist, reject bootstrap.
3. Delegate to `create_organization` with a special audit action.

That design is nice because it keeps the “create org” behavior centralized while still enforcing the one-time bootstrap rule.

`create_organization` is the most important function in the file:
1. Create an `Organization`.
2. Create a `User`.
3. Flush so IDs exist.
4. Create a `Membership` with role `org_admin`.
5. Create default streams via `ensure_default_streams`.
6. Issue an admin API token.
7. Write an audit log entry.
8. Commit and return the created records plus plaintext token.

`login_user` is narrower:
1. Look up user by email.
2. Verify password hash.
3. Look up organization by slug.
4. Verify membership in that org.
5. Issue a fresh token with the membership role.
6. Commit and return the org, user, token, and role.

Notice what this means: login is not only “is the password right?” It is also “does this user belong to the requested organization?”

The remaining functions are more admin-oriented:
- `create_user_in_org` adds a new user and membership under the current org.
- `create_token_for_org` issues a user, ingest, or service token in the current org.
- `revoke_token` only revokes tokens in the caller’s org.

## How It Connects To Other Files

Inbound relationships:
- `app/api.py` calls these functions from setup, auth, org, user, and token routes.

Outbound relationships:
- `app.models.py` provides `Organization`, `User`, `Membership`, `ApiToken`, and `TokenType`.
- `app.security.py` provides password hashing, password verification, and token creation helpers.
- `app/services/common.py` provides default-stream creation and audit logging.

Important contracts:
- `create_organization` assumes stream defaults are part of org creation, not a later optional step.
- `login_user` assumes email is globally unique at the `User` level.
- `revoke_token` assumes org ownership is a sufficient boundary for revocation rights.

## Important Design Choices

- Bootstrap as a one-time global operation
  Tradeoff: simple and explicit, but tied to current system emptiness rather than a dedicated setup state machine.

- Membership-based org access
  This separates user identity from org membership and role, which is a strong multi-tenant pattern.

- Token issuance during login
  Likely chosen to keep the auth flow stateless from the client’s perspective.

- Audit logging directly in the service
  This keeps security-relevant side effects near the business action rather than hoping every route remembers to log them.

- Default streams created during org creation
  This removes an entire class of “new org exists but cannot ingest anything yet” setup bugs.

## Things A Junior Dev Should Notice

- The code issues plaintext tokens only once, at creation time. After that, only hashes remain in storage.
- `create_organization` does several writes as one business action. If you change it, think transactionally.
- Email uniqueness lives on the `User` model, not per organization. That is a product decision with consequences.
- `login_user` does not return membership details beyond role, so callers should not assume richer user-org context is present.

Easy bug territory:
- forgetting to audit-log a new admin action
- adding org creation behavior without default streams
- weakening membership checks when adding a new auth flow

## Code Review Lens

If this file were in a pull request, focus on:

- Correctness risks
  - issuing tokens to the wrong org
  - bypassing membership checks during login
  - revoking tokens outside the caller’s organization

- Edge cases
  - duplicate org slugs or duplicate emails
  - partial failures during org creation
  - expired versus revoked token semantics

- Maintainability concerns
  - duplicated creation logic instead of reusing `create_organization`

- Missing validation
  - role strings accepted without policy review
  - token-type handling that drifts from `TokenType`

- State consistency
  - new writes added without thinking about whether they must commit with the rest

- Error handling
  - meaningful auth failures flattened into one ambiguous case

- Testability
  - auth changes should add tests for both allowed and denied paths

## Common Change Scenarios

### 1. Add a new login rule

Before editing:
- inspect `app/security.py`
- inspect route behavior in `app/api.py`
- inspect tests for login and token use

### 2. Change organization bootstrap semantics

Before editing:
- inspect `bootstrap_platform`
- inspect how tests instantiate a fresh app/database
- think about idempotency and repeated setup attempts

### 3. Add a new token type or token policy

Before editing:
- inspect `TokenType` in `app/models.py`
- inspect `app/deps.py` for validation behavior
- inspect permission handling in `app/permissions.py`

### 4. Add more audit coverage

Before editing:
- inspect `app/services/common.py`
- identify which admin actions currently log and which do not

## Suggested Exercises

1. Explain why bootstrap delegates to `create_organization` instead of duplicating its logic.
2. Trace how an organization ends up with default streams.
3. Propose one regression test around token revocation.
4. Identify one product decision in this file that might change if the system became enterprise-grade.

## Observed Facts vs Inference

### Observed Facts

- Bootstrap is allowed only when zero organizations exist.
- Organization creation also creates an admin user, admin membership, default streams, an admin token, and an audit record.
- Login requires both valid credentials and membership in the target organization.

### Inference

- The author wanted org creation to be “ready to use” immediately.
- The service is optimized for operational simplicity more than for supporting many exotic identity flows.
