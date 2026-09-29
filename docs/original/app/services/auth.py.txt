from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Organization, TokenType, User
from app.security import Principal, create_api_token, hash_password, verify_password
from app.services.common import ensure_default_streams, write_audit_log


def bootstrap_platform(db: Session, org_name: str, org_slug: str, email: str, password: str, display_name: str) -> tuple[Organization, User, str]:
    existing_orgs = db.scalar(select(func.count()).select_from(Organization))
    if existing_orgs:
        raise ValueError("Bootstrap already completed")
    return create_organization(db, org_name, org_slug, email, password, display_name, audit_action="bootstrap")


def create_organization(
    db: Session,
    org_name: str,
    org_slug: str,
    email: str,
    password: str,
    display_name: str,
    audit_action: str = "organization.create",
) -> tuple[Organization, User, str]:
    from app.models import Membership

    org = Organization(name=org_name, slug=org_slug)
    user = User(email=email, password_hash=hash_password(password), display_name=display_name)
    db.add_all([org, user])
    db.flush()
    db.add(Membership(user_id=user.id, organization_id=org.id, role="org_admin"))
    ensure_default_streams(db, org)
    token, plain = create_api_token(org.id, "org-admin", TokenType.user, "org_admin", [], user.id)
    db.add(token)
    write_audit_log(db, org.id, user.id, audit_action, "organization", str(org.id), {"org_slug": org_slug})
    db.commit()
    return org, user, plain


def login_user(db: Session, email: str, password: str, org_slug: str) -> tuple[Organization, User, str, str]:
    from app.models import Membership

    user = db.scalar(select(User).where(User.email == email))
    if not user or not verify_password(password, user.password_hash):
        raise ValueError("Invalid credentials")
    org = db.scalar(select(Organization).where(Organization.slug == org_slug))
    if not org:
        raise LookupError("Organization not found")
    membership = db.scalar(
        select(Membership).where(Membership.user_id == user.id, Membership.organization_id == org.id)
    )
    if not membership:
        raise PermissionError("User is not a member of the organization")
    token, plain = create_api_token(org.id, f"login-{user.email}", TokenType.user, membership.role, [], user.id)
    db.add(token)
    db.commit()
    return org, user, plain, membership.role


def create_user_in_org(
    db: Session,
    principal: Principal,
    email: str,
    password: str,
    display_name: str,
    role: str,
) -> User:
    from app.models import Membership

    user = User(email=email, password_hash=hash_password(password), display_name=display_name)
    db.add(user)
    db.flush()
    db.add(Membership(user_id=user.id, organization_id=principal.organization_id, role=role))
    write_audit_log(db, principal.organization_id, principal.user_id, "user.create", "user", str(user.id), {"role": role})
    db.commit()
    return user


def create_token_for_org(
    db: Session,
    principal: Principal,
    name: str,
    token_type: str,
    role: str,
    scopes: list[str],
    expires_in_days: int | None,
):
    token, plain = create_api_token(
        principal.organization_id,
        name,
        TokenType(token_type),
        role,
        scopes,
        user_id=principal.user_id if token_type == "user" else None,
        expires_in_days=expires_in_days,
    )
    db.add(token)
    db.flush()
    write_audit_log(db, principal.organization_id, principal.user_id, "token.create", "api_token", str(token.id), {"name": name, "type": token_type})
    db.commit()
    db.refresh(token)
    return token, plain


def revoke_token(db: Session, principal: Principal, token_id: int) -> None:
    from app.models import ApiToken

    token = db.get(ApiToken, token_id)
    if not token or token.organization_id != principal.organization_id:
        raise LookupError("Token not found")
    token.is_active = False
    write_audit_log(db, principal.organization_id, principal.user_id, "token.revoke", "api_token", str(token_id))
    db.commit()
