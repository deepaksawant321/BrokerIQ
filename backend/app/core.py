"""Shared services: RBAC, auth dependency, audit trail, event bus, notifications, AI usage logging."""
import hmac
from collections import defaultdict
from typing import Callable

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from . import models as m
from .db import get_db
from .security import decode_token, mask_email, mask_name, mask_phone

# ---------------------------------------------------------------- roles & permissions
SUPER_ADMIN, BUSINESS_HEAD, SALES_MANAGER, RM, COMPLIANCE, ANALYST, VIEWER = (
    "Super Admin", "Business Head", "Sales Manager", "Relationship Manager",
    "Compliance Officer", "Data Analyst", "Management Viewer",
)
ALL_ROLES = [SUPER_ADMIN, BUSINESS_HEAD, SALES_MANAGER, RM, COMPLIANCE, ANALYST, VIEWER]

# permission -> roles allowed
PERMISSIONS: dict[str, set[str]] = {
    "dashboard.view": set(ALL_ROLES),
    "customers.view": {SUPER_ADMIN, BUSINESS_HEAD, SALES_MANAGER, RM, ANALYST},
    "customers.pii": {SUPER_ADMIN, SALES_MANAGER, RM},  # unmasked contact data
    "activation.view": {SUPER_ADMIN, BUSINESS_HEAD, SALES_MANAGER, RM, ANALYST},
    "activation.run": {SUPER_ADMIN, BUSINESS_HEAD, ANALYST},
    "campaigns.manage": {SUPER_ADMIN, BUSINESS_HEAD, SALES_MANAGER},
    "calls.view": {SUPER_ADMIN, BUSINESS_HEAD, SALES_MANAGER, RM, COMPLIANCE},
    "calls.upload": {SUPER_ADMIN, SALES_MANAGER, RM, COMPLIANCE},
    "transcripts.view": {SUPER_ADMIN, COMPLIANCE},  # sensitive: least privilege
    "compliance.review": {SUPER_ADMIN, COMPLIANCE},
    "compliance.rules": {SUPER_ADMIN, COMPLIANCE},
    "advisor.use": {SUPER_ADMIN, SALES_MANAGER, RM},
    "advisor.approve": {SUPER_ADMIN, RM, SALES_MANAGER},
    "knowledge.view": {SUPER_ADMIN, BUSINESS_HEAD, SALES_MANAGER, RM, COMPLIANCE, ANALYST},
    "knowledge.manage": {SUPER_ADMIN, COMPLIANCE},
    "models.view": {SUPER_ADMIN, BUSINESS_HEAD, ANALYST},
    "users.manage": {SUPER_ADMIN},
    "audit.view": {SUPER_ADMIN, COMPLIANCE},
    "config.manage": {SUPER_ADMIN},
}

_bearer = HTTPBearer(auto_error=False)


SESSION_COOKIE, REFRESH_COOKIE, CSRF_COOKIE = "biq_session", "biq_refresh", "biq_csrf"
_SAFE = {"GET", "HEAD", "OPTIONS"}


def current_user(request: Request, cred: HTTPAuthorizationCredentials | None = Depends(_bearer),
                 db: Session = Depends(get_db)) -> m.User:
    """Bearer header (API clients) or the httpOnly session cookie (browser). A header always wins - an invalid header
    is never rescued by a cookie. Cookie-authenticated writes also need the double-submit CSRF header."""
    if cred:
        token = cred.credentials
    else:
        token = request.cookies.get(SESSION_COOKIE)
        if token and request.method not in _SAFE:
            sent, jar = request.headers.get("X-CSRF-Token", ""), request.cookies.get(CSRF_COOKIE, "")
            if not sent or not jar or not hmac.compare_digest(sent, jar):
                raise HTTPException(403, "Missing or invalid CSRF token")
    if not token:
        raise HTTPException(401, "Not authenticated")
    try:
        payload = decode_token(token)
    except Exception:
        raise HTTPException(401, "Invalid or expired token")
    user = db.get(m.User, int(payload["sub"]))
    if not user or not user.is_active:
        raise HTTPException(401, "User inactive")
    return user


def require(perm: str) -> Callable:
    allowed = PERMISSIONS[perm]

    def dep(user: m.User = Depends(current_user)) -> m.User:
        if user.role.name not in allowed:
            raise HTTPException(403, f"Role '{user.role.name}' lacks permission '{perm}'")
        return user

    return dep


def can(user: m.User, perm: str) -> bool:
    return user.role.name in PERMISSIONS[perm]


def scope_customer_ids(db: Session, user: m.User) -> set[int] | None:
    """Relationship Managers only see their own book. None => unrestricted."""
    if user.role.name != RM:
        return None
    if not user.advisor_id:
        return set()
    rows = db.query(m.RelationshipManager.customer_id).filter_by(advisor_id=user.advisor_id, is_current=True)
    return {r[0] for r in rows}


def ensure_customer_access(db: Session, user: m.User, customer_id: int) -> None:
    ids = scope_customer_ids(db, user)
    if ids is not None and customer_id not in ids:
        raise HTTPException(403, "Customer is outside your assigned portfolio")


def present_customer(c: m.Customer, user: m.User) -> dict:
    pii = can(user, "customers.pii")
    return {
        "id": c.id, "client_code": c.client_code,
        "full_name": c.full_name if pii else mask_name(c.full_name),
        "email": c.email if pii else mask_email(c.email),
        "phone": c.phone if pii else mask_phone(c.phone),
        "city": c.city, "age_band": c.age_band, "risk_profile": c.risk_profile,
        "status": c.status, "onboarded_on": c.onboarded_on.isoformat(),
        "consent_marketing": c.consent_marketing, "pref_channel": c.pref_channel,
        "do_not_contact": c.do_not_contact,
    }


# ---------------------------------------------------------------- audit
def audit(db: Session, user: m.User | None, action: str, entity: str, entity_id=None, detail: dict | None = None,
          request: Request | None = None) -> None:
    db.add(m.AuditLog(
        user_id=user.id if user else None, action=action, entity=entity,
        entity_id=str(entity_id) if entity_id is not None else None, detail=detail or {},
        ip=request.client.host if request and request.client else None,
    ))
    db.commit()


# ---------------------------------------------------------------- notifications
def notify(db: Session, title: str, body: str = "", role: str | None = None, user_id: int | None = None,
           link: str | None = None) -> None:
    db.add(m.Notification(title=title, body=body, target_role=role, user_id=user_id, link=link))
    db.commit()


# ---------------------------------------------------------------- event bus (cross-module integration)
_handlers: dict[str, list[Callable]] = defaultdict(list)


def subscribe(event_name: str):
    def deco(fn):
        _handlers[event_name].append(fn)
        return fn
    return deco


def publish(db: Session, name: str, customer_id: int | None = None, payload: dict | None = None) -> m.DomainEvent:
    """Persist the event, then dispatch to subscribers. Handler failures never break the publisher;
    they are recorded on the event (handled=False) for replay."""
    ev = m.DomainEvent(name=name, customer_id=customer_id, payload=payload or {})
    db.add(ev)
    db.commit()
    for h in _handlers.get(name, []):
        try:
            h(db, ev)
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            ev.handled = False
            ev.payload = {**ev.payload, "handler_error": f"{h.__name__}: {exc}"}
            db.add(ev)
            db.commit()
    return ev
