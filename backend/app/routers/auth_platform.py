import secrets
import uuid
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr
from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import models as m
from ..config import get_settings
from ..core import ALL_ROLES, CSRF_COOKIE, PERMISSIONS, REFRESH_COOKIE, SESSION_COOKIE, audit, current_user, require
from ..db import get_db
from ..security import create_token, hash_opaque, hash_password, mask_email, new_opaque_token, verify_password

router = APIRouter()


class LoginIn(BaseModel):
    email: str
    password: str


def _set_cookies(response: Response, user: m.User, refresh_raw: str, csrf: str | None = None) -> None:
    st = get_settings()
    secure = st.environment != "dev"  # browsers only accept Secure cookies over https (localhost is exempt, but keep dev simple)
    csrf = csrf or secrets.token_urlsafe(32)
    response.set_cookie(SESSION_COOKIE, create_token(user.id, user.role.name, st.session_minutes), httponly=True, secure=secure,
                        samesite="lax", max_age=st.session_minutes * 60, path="/")
    response.set_cookie(REFRESH_COOKIE, refresh_raw, httponly=True, secure=secure, samesite="lax",
                        max_age=st.refresh_days * 86400, path="/api/auth")  # sent only to the auth endpoints
    response.set_cookie(CSRF_COOKIE, csrf, httponly=False, secure=secure, samesite="lax",  # JS must read this one
                        max_age=st.refresh_days * 86400, path="/")


def _issue_refresh(db: Session, user: m.User, family: str | None = None) -> tuple[str, m.RefreshToken]:
    raw, digest = new_opaque_token()
    row = m.RefreshToken(user_id=user.id, family=family or str(uuid.uuid4()), token_hash=digest,
                         expires_at=datetime.utcnow() + timedelta(days=get_settings().refresh_days))
    db.add(row)
    db.flush()
    return raw, row


def _clear_cookies(response: Response) -> None:
    for name, path in ((SESSION_COOKIE, "/"), (REFRESH_COOKIE, "/api/auth"), (CSRF_COOKIE, "/")):
        response.delete_cookie(name, path=path)


@router.post("/auth/login")
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    st = get_settings()
    ip = request.client.host if request.client else None
    if ip:  # per-IP throttle on top of the per-account lockout: stops one source from spraying many accounts
        since = datetime.utcnow() - timedelta(minutes=st.login_ip_window_minutes)
        recent = db.query(m.AuditLog).filter(m.AuditLog.action == "login_failed", m.AuditLog.ip == ip, m.AuditLog.at >= since).count()
        if recent >= st.login_ip_limit:
            raise HTTPException(429, "Too many failed sign-ins from this address; try again later",
                                headers={"Retry-After": str(st.login_ip_window_minutes * 60)})
    u = m.User.by_email(db, body.email)
    if u and u.locked_until and u.locked_until > datetime.utcnow():
        raise HTTPException(423, "Account temporarily locked after repeated failures")
    if not u or not u.is_active or not verify_password(body.password, u.password_hash):
        if u:
            u.failed_logins += 1
            if u.failed_logins >= 5:
                u.locked_until = datetime.utcnow() + timedelta(minutes=15)
                u.failed_logins = 0
            db.commit()
        audit(db, u, "login_failed", "User", u.id if u else None, {"email": mask_email(body.email)}, request)
        raise HTTPException(401, "Invalid credentials")
    u.failed_logins = 0
    refresh_raw, _ = _issue_refresh(db, u)
    db.commit()
    audit(db, u, "login", "User", u.id, request=request)
    _set_cookies(response, u, refresh_raw)
    # access_token in the body is for non-browser API clients; the browser UI ignores it and uses the httpOnly cookie.
    return {"access_token": create_token(u.id, u.role.name), "token_type": "bearer", "user": me_payload(u)}


@router.post("/auth/refresh")
def refresh(request: Request, response: Response, db: Session = Depends(get_db)):
    """Rotate the refresh token and issue a fresh session cookie. Cookie-authenticated, so CSRF-protected."""
    raw = request.cookies.get(REFRESH_COOKIE)
    sent, jar = request.headers.get("X-CSRF-Token", ""), request.cookies.get(CSRF_COOKIE, "")
    if not raw:
        raise HTTPException(401, "No refresh token")
    if not sent or not jar or not secrets.compare_digest(sent, jar):
        raise HTTPException(403, "Missing or invalid CSRF token")
    row = db.query(m.RefreshToken).filter_by(token_hash=hash_opaque(raw)).first()
    if not row:
        _clear_cookies(response)
        raise HTTPException(401, "Invalid refresh token")
    now = datetime.utcnow()
    if row.revoked_at:  # a rotated token came back: replay or theft -> kill every token from that login
        db.query(m.RefreshToken).filter_by(family=row.family, revoked_at=None).update({"revoked_at": now})
        db.commit()
        audit(db, db.get(m.User, row.user_id), "refresh_reuse_detected", "User", row.user_id, {"family": row.family[:8]}, request)
        _clear_cookies(response)
        raise HTTPException(401, "Refresh token was already used; please sign in again")
    user = db.get(m.User, row.user_id)
    if row.expires_at < now or not user or not user.is_active:
        _clear_cookies(response)
        raise HTTPException(401, "Session expired; please sign in again")
    new_raw, new_row = _issue_refresh(db, user, row.family)
    row.revoked_at, row.replaced_by = now, new_row.id
    db.commit()
    _set_cookies(response, user, new_raw, jar)  # CSRF value is stable for the session
    return me_payload(user)


@router.post("/auth/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    raw = request.cookies.get(REFRESH_COOKIE)
    row = db.query(m.RefreshToken).filter_by(token_hash=hash_opaque(raw)).first() if raw else None
    if row:
        db.query(m.RefreshToken).filter_by(family=row.family, revoked_at=None).update({"revoked_at": datetime.utcnow()})
        db.commit()
        audit(db, db.get(m.User, row.user_id), "logout", "User", row.user_id, request=request)
    _clear_cookies(response)
    return {"ok": True}


def me_payload(u: m.User) -> dict:
    return {"id": u.id, "email": u.email, "full_name": u.full_name, "role": u.role.name, "advisor_id": u.advisor_id,
            "permissions": sorted(p for p, roles in PERMISSIONS.items() if u.role.name in roles)}


@router.get("/auth/me")
def me(user: m.User = Depends(current_user)):
    return me_payload(user)


# ------------------------------------------------------------------ users
class UserIn(BaseModel):
    email: str
    full_name: str
    password: str
    role: str
    advisor_id: int | None = None


@router.get("/users")
def list_users(user=Depends(require("users.manage")), db: Session = Depends(get_db)):
    return [{"id": u.id, "email": u.email, "full_name": u.full_name, "role": u.role.name, "is_active": u.is_active,
             "advisor_id": u.advisor_id} for u in db.query(m.User).order_by(m.User.id)]


@router.post("/users")
def create_user(body: UserIn, request: Request, user=Depends(require("users.manage")), db: Session = Depends(get_db)):
    if body.role not in ALL_ROLES:
        raise HTTPException(422, "Unknown role")
    if len(body.password) < 12:
        raise HTTPException(422, "Password must be at least 12 characters")
    if m.User.by_email(db, body.email):
        raise HTTPException(409, "A user with this email already exists")
    role = db.query(m.Role).filter_by(name=body.role).one()
    u = m.User(email=body.email.lower().strip(), full_name=body.full_name, password_hash=hash_password(body.password),
               role_id=role.id, advisor_id=body.advisor_id)
    db.add(u)
    db.commit()
    audit(db, user, "user_created", "User", u.id, {"role": body.role}, request)
    return {"id": u.id}


@router.patch("/users/{uid}/active")
def set_active(uid: int, active: bool, request: Request, user=Depends(require("users.manage")), db: Session = Depends(get_db)):
    u = db.get(m.User, uid)
    if not u:
        raise HTTPException(404)
    if u.id == user.id and not active:
        raise HTTPException(400, "You cannot deactivate yourself")
    u.is_active = active
    db.commit()
    audit(db, user, "user_active_changed", "User", uid, {"active": active}, request)
    return {"ok": True}


# ------------------------------------------------------------------ audit, config, notifications, AI governance
@router.get("/audit-logs")
def audit_logs(limit: int = 200, action: str | None = None, user=Depends(require("audit.view")), db: Session = Depends(get_db)):
    q = db.query(m.AuditLog).order_by(m.AuditLog.id.desc())
    if action:
        q = q.filter(m.AuditLog.action == action)
    return [{"id": a.id, "at": a.at.isoformat(), "user_id": a.user_id, "action": a.action, "entity": a.entity,
             "entity_id": a.entity_id, "detail": a.detail, "ip": a.ip} for a in q.limit(min(limit, 1000))]


@router.get("/config")
def get_config(user=Depends(require("config.manage")), db: Session = Depends(get_db)):
    return [{"key": c.key, "value": c.value, "description": c.description} for c in db.query(m.SystemConfig)]


class ConfigIn(BaseModel):
    value: str


@router.put("/config/{key}")
def set_config(key: str, body: ConfigIn, request: Request, user=Depends(require("config.manage")), db: Session = Depends(get_db)):
    c = db.get(m.SystemConfig, key)
    if not c:
        raise HTTPException(404)
    old, c.value = c.value, body.value
    db.commit()
    audit(db, user, "config_changed", "SystemConfig", key, {"old": old, "new": body.value}, request)
    return {"ok": True}


@router.get("/notifications")
def notifications(user=Depends(current_user), db: Session = Depends(get_db)):
    q = db.query(m.Notification).filter((m.Notification.user_id == user.id) | (m.Notification.target_role == user.role.name))
    return [{"id": n.id, "title": n.title, "body": n.body, "link": n.link, "at": n.created_at.isoformat(), "is_read": n.is_read}
            for n in q.order_by(m.Notification.id.desc()).limit(50)]


@router.post("/notifications/{nid}/read")
def read_notification(nid: int, user=Depends(current_user), db: Session = Depends(get_db)):
    n = db.get(m.Notification, nid)
    if n:
        n.is_read = True
        db.commit()
    return {"ok": True}


@router.get("/ai/models")
def ai_models(user=Depends(require("models.view")), db: Session = Depends(get_db)):
    return [{"id": v.id, "name": v.name, "version": v.version, "module": v.module, "algorithm": v.algorithm,
             "trained_at": v.trained_at.isoformat(), "train_cutoff": str(v.train_cutoff) if v.train_cutoff else None,
             "metrics": {k: x for k, x in (v.metrics or {}).items() if k != "drift_reference"},  # reference bins are large
             "is_active": v.is_active, "notes": v.notes}
            for v in db.query(m.AIModelVersion).order_by(m.AIModelVersion.id.desc())]


@router.get("/ai/drift")
def drift_reports(limit: int = 10, user=Depends(require("models.view")), db: Session = Depends(get_db)):
    rows = db.query(m.DriftReport).order_by(m.DriftReport.id.desc()).limit(min(limit, 50)).all()
    return [{"id": r.id, "model_version_id": r.model_version_id, "checked_at": r.checked_at.isoformat(), "as_of": str(r.as_of),
             "status": r.status, "max_feature_psi": r.max_feature_psi, "score_psi": r.score_psi, "realised_auc": r.realised_auc,
             "n_current": r.n_current, "retrain_recommended": r.retrain_recommended, "details": r.details,
             "triggered_by": r.triggered_by} for r in rows]


@router.post("/ai/drift/check")
def drift_check(request: Request, user=Depends(require("activation.run")), db: Session = Depends(get_db)):
    """Measure drift of the active model now. Never retrains by itself: retraining (POST /activation/run) stays a
    deliberate, audited action - this only reports and recommends."""
    from datetime import date as _date
    from customer_activation.engine import run_drift_check
    days = int(db.get(m.SystemConfig, "dormancy_days").value)
    horizon = int(db.get(m.SystemConfig, "reactivation_horizon_days").value)
    try:
        res = run_drift_check(db, m, _date.today(), days, horizon, user.id)
    except ValueError as e:
        raise HTTPException(409, str(e))
    audit(db, user, "drift_check_run", "DriftReport", res["id"], {"status": res["status"], "retrain": res["retrain_recommended"]}, request)
    return res


@router.get("/ai/usage")
def ai_usage(user=Depends(require("models.view")), db: Session = Depends(get_db)):
    rows = db.query(m.AIUsageLog.module, m.AIUsageLog.provider, m.AIUsageLog.is_mock, func.count(), func.sum(m.AIUsageLog.prompt_tokens),
                    func.sum(m.AIUsageLog.completion_tokens), func.sum(m.AIUsageLog.cost_usd),
                    func.sum(m.AIUsageLog.blocked.cast(__import__("sqlalchemy").Integer))
                    ).group_by(m.AIUsageLog.module, m.AIUsageLog.provider, m.AIUsageLog.is_mock).all()
    return [{"module": r[0], "provider": r[1], "is_mock": r[2], "calls": r[3], "prompt_tokens": int(r[4] or 0),
             "completion_tokens": int(r[5] or 0), "cost_usd": round(float(r[6] or 0), 4), "blocked": int(r[7] or 0)} for r in rows]


@router.get("/events")
def events(limit: int = 100, user=Depends(require("models.view")), db: Session = Depends(get_db)):
    return [{"id": e.id, "at": e.at.isoformat(), "name": e.name, "customer_id": e.customer_id, "payload": e.payload, "handled": e.handled}
            for e in db.query(m.DomainEvent).order_by(m.DomainEvent.id.desc()).limit(min(limit, 500))]
