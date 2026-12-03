from datetime import datetime, timedelta
import pytest
from fastapi.testclient import TestClient
from conftest import PW


@pytest.fixture()
def browser(client):
    """A fresh cookie jar, like a browser."""
    from app.main import app
    with TestClient(app) as c:
        yield c


def _login(c, email="admin@brokeriq.demo", pw=PW):
    return c.post("/api/auth/login", json={"email": email, "password": pw})


def test_login_sets_httponly_session_and_refresh_cookies_and_readable_csrf(browser):
    r = _login(browser)
    assert r.status_code == 200
    sc = r.headers.get_list("set-cookie")
    sess = next(c for c in sc if c.startswith("biq_session="))
    ref = next(c for c in sc if c.startswith("biq_refresh="))
    csrf = next(c for c in sc if c.startswith("biq_csrf="))
    assert "httponly" in sess.lower() and "samesite=lax" in sess.lower() and "path=/;" in sess.lower().replace("path=/", "path=/;", 1)
    assert "httponly" in ref.lower() and "path=/api/auth" in ref.lower()          # refresh token only travels to auth endpoints
    assert "httponly" not in csrf.lower()                                          # JS must be able to read the CSRF value
    assert browser.get("/api/auth/me").status_code == 200                          # cookie alone authenticates reads


def test_cookie_writes_need_the_csrf_header_but_bearer_clients_do_not(browser, H):
    _login(browser)
    url = "/api/advisor/query"
    body = {"question": "What is our policy on contacting dormant customers?"}
    assert browser.post(url, json=body).status_code == 403                                      # no CSRF header
    assert browser.post(url, json=body, headers={"X-CSRF-Token": "wrong"}).status_code == 403
    ok = browser.post(url, json=body, headers={"X-CSRF-Token": browser.cookies.get("biq_csrf")})
    assert ok.status_code == 200
    assert browser.get("/api/auth/me").status_code == 200                                       # reads never need it
    assert TestClient(browser.app).post(url, json=body, headers=H["admin"]).status_code == 200  # Bearer client unaffected


def test_a_bad_bearer_header_is_not_rescued_by_a_cookie(browser):
    _login(browser)
    assert browser.get("/api/auth/me", headers={"Authorization": "Bearer garbage"}).status_code == 401


def test_refresh_rotates_and_reuse_of_an_old_token_revokes_the_family(browser):
    _login(browser)
    old = browser.cookies.get("biq_refresh")
    h = {"X-CSRF-Token": browser.cookies.get("biq_csrf")}
    assert browser.post("/api/auth/refresh").status_code == 403                    # CSRF required
    r = browser.post("/api/auth/refresh", headers=h)
    assert r.status_code == 200 and r.json()["email"] == "admin@brokeriq.demo"
    new = browser.cookies.get("biq_refresh")
    assert new and new != old                                                      # rotated
    replay = TestClient(browser.app)                                               # an attacker replaying the stolen old token
    replay.cookies.set("biq_refresh", old, path="/api/auth")
    replay.cookies.set("biq_csrf", "x")
    assert replay.post("/api/auth/refresh", headers={"X-CSRF-Token": "x"}).status_code == 401
    assert browser.post("/api/auth/refresh", headers={"X-CSRF-Token": browser.cookies.get("biq_csrf")}).status_code == 401   # family dead
    from app.db import SessionLocal
    from app import models as m
    with SessionLocal() as db:
        assert db.query(m.AuditLog).filter_by(action="refresh_reuse_detected").count() >= 1


def test_expired_refresh_token_is_rejected_and_logout_revokes(browser):
    _login(browser)
    h = {"X-CSRF-Token": browser.cookies.get("biq_csrf")}
    from app.db import SessionLocal
    from app import models as m
    from app.security import hash_opaque
    with SessionLocal() as db:
        row = db.query(m.RefreshToken).filter_by(token_hash=hash_opaque(browser.cookies.get("biq_refresh"))).one()
        row.expires_at = datetime.utcnow() - timedelta(minutes=1)
        db.commit()
    assert browser.post("/api/auth/refresh", headers=h).status_code == 401
    _login(browser)
    tok = browser.cookies.get("biq_refresh")
    assert browser.post("/api/auth/logout").status_code == 200
    assert browser.get("/api/auth/me").status_code == 401                          # cookies cleared
    stale = TestClient(browser.app)
    stale.cookies.set("biq_refresh", tok, path="/api/auth"); stale.cookies.set("biq_csrf", "x")
    assert stale.post("/api/auth/refresh", headers={"X-CSRF-Token": "x"}).status_code == 401   # server-side revoked, not just cleared


def test_only_a_hash_of_the_refresh_token_is_stored(browser):
    _login(browser)
    raw = browser.cookies.get("biq_refresh")
    from app.db import SessionLocal
    from app import models as m
    with SessionLocal() as db:
        assert db.query(m.RefreshToken).filter_by(token_hash=raw).count() == 0
        assert all(len(r.token_hash) == 64 for r in db.query(m.RefreshToken).all())


def test_per_ip_login_throttle(browser, monkeypatch):
    from app.config import get_settings
    from app.db import SessionLocal
    from app import models as m
    monkeypatch.setattr(get_settings(), "login_ip_limit", 4)
    try:
        for i in range(4):
            assert _login(browser, f"nobody{i}@example.com", "x").status_code == 401   # unknown accounts: no per-account lock to hide behind
        r = _login(browser, "admin@brokeriq.demo", PW)                                  # even the right password is refused now
        assert r.status_code == 429 and r.headers.get("retry-after")
    finally:
        with SessionLocal() as db:                                                      # don't poison later tests' logins
            db.query(m.AuditLog).filter_by(action="login_failed").delete()
            db.commit()
    assert _login(browser).status_code == 200
