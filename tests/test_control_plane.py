"""Operator console: named accounts, mandatory TOTP MFA, roles, lockout, session revocation, and the instance guards."""
import base64
import http.server
import json
import os
import sys
import threading
import time

import pytest
from fastapi.testclient import TestClient

from conftest import ROOT

sys.path.insert(0, str(ROOT / "control-plane"))
H = {"X-CP-Request": "1"}
PW = "Correct-Horse-Battery-9"


def pw(username: str) -> str:
    import hashlib
    return PW + hashlib.sha1(username.encode()).hexdigest()[:6]  # never contains the username (policy refuses that)


@pytest.fixture(scope="module")
def cp(tmp_path_factory):
    base = tmp_path_factory.mktemp("cp_instances")
    os.environ["BROKERIQ_INSTANCES_DIR"] = str(base)
    import cp_app, cp_auth
    cp_auth.init_store()
    cp_auth.ITERS = 2000  # tests only: new hashes are cheap (production default 600k, covered by test_hash_cost_default)
    yield cp_app, cp_auth, base
    os.environ.pop("BROKERIQ_INSTANCES_DIR", None)


def client(cp_app):
    return TestClient(cp_app.app)


def onboard(cp_app, auth, username, role="admin", created_by="cli"):
    """Create an account and drive the real sign-in flow to the end. Returns (client, totp_secret, recovery_codes)."""
    tmp = auth.create(username, role, created_by)
    c = client(cp_app)
    cp_app._fail.clear()
    assert c.post("/cp/login", json={"user": username, "password": tmp}, headers=H).json() == {"next": "change_password"}
    assert c.post("/cp/auth/password", json={"new_password": pw(username)}, headers=H).json() == {"next": "enrol"}
    secret = c.post("/cp/auth/mfa/enrol", headers=H).json()["secret"]
    r = c.post("/cp/auth/mfa/verify", json={"code": auth.totp_now(secret)}, headers=H)
    assert r.status_code == 200, r.text
    return c, secret, r.json()["recovery_codes"]


def signin(cp_app, auth, username, secret, code=None):
    c = client(cp_app)
    cp_app._fail.clear()
    r = c.post("/cp/login", json={"user": username, "password": pw(username)}, headers=H)
    assert r.status_code == 200 and r.json() == {"next": "mfa"}, r.text
    step = int(time.time()) // 30
    return c, c.post("/cp/auth/mfa/verify", json={"code": code or auth.totp_code(secret, step + 1)}, headers=H)  # +1: never reuse a used step


def test_totp_matches_rfc6238_vectors_and_resists_replay(cp):
    _, auth, _ = cp
    sec = base64.b32encode(b"12345678901234567890").decode()
    for t, exp in [(59, "94287082"), (1111111109, "07081804"), (1234567890, "89005924"), (2000000000, "69279037")]:
        assert auth.totp_code(sec, t // 30, 8) == exp
    now = 1_700_000_000
    code = auth.totp_code(sec, now // 30)
    assert auth.check_totp(sec, code, 0, now) == now // 30
    assert auth.check_totp(sec, code, now // 30, now) is None                     # same step again = replay
    assert auth.check_totp(sec, auth.totp_code(sec, now // 30 - 1), 0, now) is not None   # one step of clock drift is fine
    assert auth.check_totp(sec, auth.totp_code(sec, now // 30 + 3), 0, now) is None       # but not far-off codes
    assert auth.check_totp(sec, "abc123", 0, now) is None and auth.check_totp(sec, "12345", 0, now) is None


def test_hash_cost_default():
    src = (ROOT / "control-plane" / "cp_auth.py").read_text(encoding="utf-8")
    assert "ITERS = 600_000" in src  # reloading the module instead would clobber the fast test override


def test_uninitialised_console_refuses(cp, tmp_path, monkeypatch):
    monkeypatch.setenv("BROKERIQ_INSTANCES_DIR", str(tmp_path))
    import cp_app
    r = client(cp_app).post("/cp/login", json={"user": "x", "password": "y"}, headers=H)
    assert r.status_code == 503 and "init" in r.json()["detail"]


def test_nothing_works_without_a_session(cp):
    cp_app, _, _ = cp
    c = client(cp_app)
    for method, path in [("get", "/cp/instances"), ("get", "/cp/audit"), ("get", "/cp/me"), ("get", "/cp/operators"),
                         ("post", "/cp/instances/x/verify"), ("post", "/cp/instances"), ("post", "/cp/operators")]:
        assert getattr(c, method)(path, headers=H).status_code in (401, 422), path
    assert c.get("/").status_code == 200  # the page itself holds no data


def test_full_onboarding_flow_gives_no_session_until_mfa(cp):
    cp_app, auth, _ = cp
    tmp = auth.create("alice", "admin", "cli")
    c = client(cp_app)
    cp_app._fail.clear()
    assert c.post("/cp/login", json={"user": "alice", "password": tmp}, headers=H).json() == {"next": "change_password"}
    assert c.get("/cp/instances", headers=H).status_code == 401                       # pending cookie is not a session
    assert c.post("/cp/auth/mfa/enrol", headers=H).status_code == 409                 # password change comes first
    assert c.post("/cp/auth/password", json={"new_password": "short"}, headers=H).status_code == 422
    assert c.post("/cp/auth/password", json={"new_password": "alice-alice-alice"}, headers=H).status_code == 422  # contains username
    assert c.post("/cp/auth/password", json={"new_password": "Correct-Horse-Battery-9"}, headers=H).json() == {"next": "enrol"}
    assert c.get("/cp/instances", headers=H).status_code == 401
    sec = c.post("/cp/auth/mfa/enrol", headers=H).json()
    assert sec["otpauth_uri"].startswith("otpauth://totp/") and sec["secret"] in sec["otpauth_uri"]
    assert c.post("/cp/auth/mfa/verify", json={"code": "000000"}, headers=H).status_code == 401
    assert c.get("/cp/instances", headers=H).status_code == 401                       # still no session
    r = c.post("/cp/auth/mfa/verify", json={"code": auth.totp_now(sec["secret"])}, headers=H)
    assert r.status_code == 200 and len(r.json()["recovery_codes"]) == 8 and r.json()["role"] == "admin"
    assert c.get("/cp/me", headers=H).json() == {"user": "alice", "role": "admin"}
    assert c.get("/cp/instances", headers=H).status_code == 200


def test_password_alone_never_opens_a_session_after_enrolment(cp):
    cp_app, auth, _ = cp
    c, secret, _ = onboard(cp_app, auth, "bob", "operator")
    c2 = client(cp_app)
    cp_app._fail.clear()
    assert c2.post("/cp/login", json={"user": "bob", "password": pw("bob")}, headers=H).json() == {"next": "mfa"}
    assert c2.get("/cp/instances", headers=H).status_code == 401
    # a pending token must not be accepted where a session is required (and vice versa)
    c2.cookies.set("cp_session", c2.cookies.get("cp_pending"))
    assert c2.get("/cp/me", headers=H).status_code == 401


def test_totp_code_cannot_be_reused_and_recovery_codes_work_once(cp):
    cp_app, auth, _ = cp
    c, secret, codes = onboard(cp_app, auth, "carol", "operator")
    code = auth.totp_code(secret, int(time.time()) // 30 + 1)
    _, r1 = signin(cp_app, auth, "carol", secret, code)
    _, r2 = signin(cp_app, auth, "carol", secret, code)
    assert r1.status_code == 200 and r2.status_code == 401                            # replay refused
    _, ok = signin(cp_app, auth, "carol", secret, codes[0])
    _, again = signin(cp_app, auth, "carol", secret, codes[0])
    assert ok.status_code == 200 and again.status_code == 401                        # consumed
    assert auth.recovery_left("carol") == 7


def test_account_locks_after_repeated_failures_even_for_the_right_password(cp):
    cp_app, auth, _ = cp
    onboard(cp_app, auth, "dave", "viewer")
    c = client(cp_app)
    for _ in range(5):
        cp_app._fail.clear()                                                         # isolate the per-account lock from the per-IP one
        assert c.post("/cp/login", json={"user": "dave", "password": "wrong-wrong-wrong"}, headers=H).status_code == 401
    cp_app._fail.clear()
    r = c.post("/cp/login", json={"user": "dave", "password": pw("dave")}, headers=H)
    assert r.status_code == 429 and "locked" in r.json()["detail"]
    assert auth.public(auth.get("dave"))["locked"] is True


def test_wrong_mfa_codes_also_count_toward_lockout(cp):
    cp_app, auth, _ = cp
    onboard(cp_app, auth, "erin", "viewer")
    c = client(cp_app)
    cp_app._fail.clear()
    c.post("/cp/login", json={"user": "erin", "password": pw("erin")}, headers=H)
    for _ in range(5):
        cp_app._fail.clear()
        assert c.post("/cp/auth/mfa/verify", json={"code": "123456"}, headers=H).status_code in (401, 429)
    assert auth.public(auth.get("erin"))["locked"] is True


def test_ip_throttle_and_unknown_user_look_the_same(cp):
    cp_app, auth, _ = cp
    c = client(cp_app)
    cp_app._fail.clear()
    r = c.post("/cp/login", json={"user": "nobody-here", "password": "whatever-whatever"}, headers=H)
    assert r.status_code == 401 and r.json()["detail"] == "Invalid credentials"
    for _ in range(4):
        c.post("/cp/login", json={"user": "nobody-here", "password": "x"}, headers=H)
    assert c.post("/cp/login", json={"user": "nobody-here", "password": "x"}, headers=H).status_code == 429
    cp_app._fail.clear()


def test_roles_viewer_operator_admin(cp):
    cp_app, auth, base = cp
    adm, _, _ = onboard(cp_app, auth, "admin1", "admin")
    opr, _, _ = onboard(cp_app, auth, "oper1", "operator")
    vwr, _, _ = onboard(cp_app, auth, "view1", "viewer")
    body = {"slug": "roleco", "name": "Role Co", "admin_email": "it@roleco.example"}
    assert vwr.get("/cp/instances", headers=H).status_code == 200 and vwr.get("/cp/audit", headers=H).status_code == 200
    assert vwr.post("/cp/instances", json=body, headers=H).status_code == 403
    assert vwr.post("/cp/instances/x/verify", headers=H).status_code == 403
    assert vwr.get("/cp/operators", headers=H).status_code == 403
    assert opr.post("/cp/instances", json=body, headers=H).status_code == 201
    assert opr.post("/cp/instances/roleco/verify", headers=H).json()["ok"] is True
    assert opr.post("/cp/instances/roleco/upgrade", json={"confirm_backup": True}, headers=H).json()["ok"] is True
    assert opr.post("/cp/instances/roleco/decommission", json={"confirm_slug": "roleco"}, headers=H).status_code == 403
    assert opr.get("/cp/operators", headers=H).status_code == 403
    assert opr.post("/cp/operators", json={"username": "x-new", "role": "admin"}, headers=H).status_code == 403
    assert adm.post("/cp/instances/roleco/decommission", json={"confirm_slug": "roleco"}, headers=H).status_code == 200


def test_admin_changes_take_effect_on_the_next_request(cp):
    cp_app, auth, _ = cp
    adm, _, _ = onboard(cp_app, auth, "boss", "admin")
    victim, vsec, _ = onboard(cp_app, auth, "temp1", "operator")
    assert victim.get("/cp/instances", headers=H).status_code == 200
    assert adm.patch("/cp/operators/temp1", json={"role": "viewer"}, headers=H).status_code == 200
    assert victim.get("/cp/instances", headers=H).status_code == 401                 # old session revoked by the epoch bump
    v2, r = signin(cp_app, auth, "temp1", vsec)
    assert r.json()["role"] == "viewer"                                              # and the new role applies
    assert adm.patch("/cp/operators/temp1", json={"active": False}, headers=H).status_code == 200
    assert v2.get("/cp/instances", headers=H).status_code == 401
    cp_app._fail.clear()
    assert client(cp_app).post("/cp/login", json={"user": "temp1", "password": pw("temp1")}, headers=H).status_code == 401
    assert adm.patch("/cp/operators/temp1", json={"active": True}, headers=H).status_code == 200
    assert adm.post("/cp/operators/temp1/reset-password", headers=H).json()["temporary_password"]
    cp_app._fail.clear()
    c = client(cp_app)
    assert c.post("/cp/login", json={"user": "temp1", "password": pw("temp1")}, headers=H).status_code == 401   # old password is dead
    cp_app._fail.clear()
    tmp = auth.reset_password("temp1")
    assert c.post("/cp/login", json={"user": "temp1", "password": tmp}, headers=H).json() == {"next": "change_password"}
    assert adm.post("/cp/operators/temp1/reset-mfa", headers=H).status_code == 200
    assert auth.get("temp1")["totp_enabled"] == 0


def test_admin_guards_self_last_admin_duplicates_and_input(cp):
    cp_app, auth, base = cp
    for u in [r["username"] for r in auth.list_all() if r["role"] == "admin"]:
        if u != "solo":
            auth.update(u, active=False)
    solo, _, _ = onboard(cp_app, auth, "solo", "admin")
    assert solo.patch("/cp/operators/solo", json={"active": False}, headers=H).status_code == 409   # self
    assert solo.patch("/cp/operators/solo", json={"role": "viewer"}, headers=H).status_code == 409
    assert solo.post("/cp/operators/solo/reset-mfa", headers=H).status_code == 409
    other, _, _ = onboard(cp_app, auth, "second", "admin")
    assert other.patch("/cp/operators/solo", json={"role": "viewer"}, headers=H).status_code == 200
    assert other.patch("/cp/operators/second", json={"role": "viewer"}, headers=H).status_code == 409  # self again
    assert auth.active_admins() == 1
    auth.update("solo", role="admin")
    assert other.post("/cp/operators", json={"username": "solo", "role": "viewer"}, headers=H).status_code == 409
    assert other.post("/cp/operators", json={"username": "Bad Name", "role": "viewer"}, headers=H).status_code == 422
    assert other.post("/cp/operators", json={"username": "okname", "role": "root"}, headers=H).status_code == 422
    assert other.patch("/cp/operators/ghost", json={"active": False}, headers=H).status_code == 404
    assert other.patch("/cp/operators/..%2f", json={"active": False}, headers=H).status_code in (404, 405)


def test_own_password_change_revokes_sessions(cp):
    cp_app, auth, _ = cp
    c, sec, _ = onboard(cp_app, auth, "frank", "operator")
    assert c.post("/cp/me/password", json={"current_password": "nope-nope-nope", "new_password": "Another-Pass-Word-12"}, headers=H).status_code == 401
    assert c.post("/cp/me/password", json={"current_password": pw("frank"), "new_password": "Another-Pass-Word-34"}, headers=H).status_code == 200
    assert c.get("/cp/me", headers=H).status_code == 401


def test_writes_need_the_custom_header_and_tampered_cookie_is_rejected(cp):
    cp_app, auth, _ = cp
    c, _, _ = onboard(cp_app, auth, "gina", "admin")
    assert c.post("/cp/instances/zzz/verify").status_code == 403
    good = c.cookies.get("cp_session")
    c.cookies.clear()
    c.cookies.set("cp_session", good[:-4] + "0000")
    assert c.get("/cp/me").status_code == 401


def test_instance_flow_validation_and_no_secret_leaks(cp):
    cp_app, auth, base = cp
    c, sec, codes = onboard(cp_app, auth, "hank", "admin")
    r = c.post("/cp/instances", json={"slug": "acme", "name": "Acme Securities", "admin_email": "it@acme.example"}, headers=H)
    assert r.status_code == 201, r.text
    first_pw = r.json()["first_admin_password"]
    env = (base / "acme" / ".env").read_text()
    secrets_ = [l.split("=", 1)[1] for l in env.splitlines() if l.startswith(("FIELD_ENCRYPTION_KEY=", "BLIND_INDEX_KEY=", "JWT_SECRET=", "DATABASE_URL="))]
    blob = c.get("/cp/instances", headers=H).text + c.get("/cp/instances/acme", headers=H).text + c.get("/cp/audit", headers=H).text \
        + json.dumps(c.get("/cp/operators", headers=H).json())
    audit_file = (base / "_control" / "audit.jsonl").read_text()
    everything = secrets_ + [first_pw, pw("hank"), sec] + codes
    for s in everything:
        assert s not in blob and s not in audit_file
    assert c.post("/cp/instances/acme/upgrade", json={}, headers=H).status_code == 422
    assert c.post("/cp/instances/acme/decommission", json={"confirm_slug": "wrong"}, headers=H).status_code == 422
    ok = {"name": "X Firm", "admin_email": "a@b.example"}
    assert c.post("/cp/instances", json={**ok, "slug": "Bad Slug"}, headers=H).status_code == 422
    assert c.post("/cp/instances", json={**ok, "slug": "good-one", "database_url": "postgresql://x"}, headers=H).status_code == 422
    assert c.post("/cp/instances", json={"slug": "acme", "name": "Again", "admin_email": "a@b.example"}, headers=H).status_code == 409
    for bad in ("%2e%2e", "..%2f..%2fetc", "_control"):
        assert c.post(f"/cp/instances/{bad}/verify", headers=H).status_code == 404
    d = c.post("/cp/instances/acme/decommission", json={"confirm_slug": "acme"}, headers=H)
    assert d.status_code == 200 and "NOT deleted" in d.json()["note"]
    archived = list((base / "_archived").glob("acme-*"))
    assert len(archived) == 1 and (archived[0] / "brokeriq.db").exists()


def test_audit_names_the_person_and_role(cp):
    cp_app, auth, base = cp
    rows = [json.loads(l) for l in (base / "_control" / "audit.jsonl").read_text().splitlines()]
    ev = {(r["actor"], r["role"], r["action"]) for r in rows}
    assert ("hank", "admin", "provision") in ev and ("oper1", "operator", "verify") in ev
    assert ("boss", "admin", "operator_updated") in ev and any(r["action"] == "mfa_enrolled" for r in rows)
    assert any(r["action"] in ("login_failed", "mfa_failed") for r in rows)


def test_decommission_refused_while_instance_is_running(cp, monkeypatch):
    cp_app, auth, base = cp
    c, _, _ = onboard(cp_app, auth, "iris", "admin")
    assert c.post("/cp/instances", json={"slug": "dupe", "name": "Dupe Co", "admin_email": "a@dupe.example"}, headers=H).status_code == 201
    monkeypatch.setattr(cp_app, "_probe", lambda m: {"reachable": True, "identity_ok": True})
    r = c.post("/cp/instances/dupe/decommission", json={"confirm_slug": "dupe"}, headers=H)
    assert r.status_code == 409 and (base / "dupe").exists()


def test_legacy_single_login_migrates_to_a_first_admin_that_must_enrol_mfa(cp, tmp_path, monkeypatch):
    monkeypatch.setenv("BROKERIQ_INSTANCES_DIR", str(tmp_path))
    import cp_auth, hashlib
    d = tmp_path / "_control"
    d.mkdir()
    salt = b"\x01" * 16
    (d / "admin.json").write_text(json.dumps({"user": "operator", "salt": salt.hex(), "iters": 1000,
                                              "hash": hashlib.pbkdf2_hmac("sha256", b"old-shared-password-1", salt, 1000).hex(), "session_secret": "x"}))
    import cp_app
    c = client(cp_app)
    r = c.post("/cp/login", json={"user": "operator", "password": "old-shared-password-1"}, headers=H)
    assert r.status_code == 200 and r.json() == {"next": "enrol"}                    # keeps its password, but MFA is now mandatory
    assert (d / "admin.json.migrated").exists() and not (d / "admin.json").exists()
    assert cp_auth.get("operator")["role"] == "admin"


def test_page_runs_under_its_own_strict_csp(cp):
    cp_app, _, _ = cp
    c = client(cp_app)
    r = c.get("/")
    csp = r.headers["content-security-policy"]
    assert "script-src 'self'" in csp and "unsafe-inline" not in csp.split("style-src")[0]
    assert "<script>" not in r.text and '<script src="/static/app.js">' in r.text
    js = c.get("/static/app.js")
    assert js.status_code == 200 and "javascript" in js.headers["content-type"] and "/cp/auth/mfa/verify" in js.text


def test_probe_flags_a_port_answering_for_the_wrong_instance():
    import cp_app

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps({"status": "ok", "instance_id": "someone-else", "llm_mode": "mock", "environment": "prod"}).encode()
            self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
        def log_message(self, *a): pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        out = cp_app._probe({"api_port": srv.server_address[1], "instance_id": "mine"})
        assert out["reachable"] is True and out["identity_ok"] is False
    finally:
        srv.shutdown()
