"""Operator console: authentication, secret hygiene, audit trail and destructive-action guards."""
import http.server
import json
import os
import sys
import threading

import pytest
from fastapi.testclient import TestClient

from conftest import ROOT

sys.path.insert(0, str(ROOT / "control-plane"))
H = {"X-CP-Request": "1"}


@pytest.fixture(scope="module")
def cp(tmp_path_factory):
    base = tmp_path_factory.mktemp("cp_instances")
    os.environ["BROKERIQ_INSTANCES_DIR"] = str(base)
    import cp_app
    pw = cp_app.init_admin()
    c = TestClient(cp_app.app)
    cp_app._fail.clear()
    yield c, cp_app, pw, base
    os.environ.pop("BROKERIQ_INSTANCES_DIR", None)


def signin(c, cp_app, pw):
    cp_app._fail.clear()
    r = c.post("/cp/login", json={"user": "operator", "password": pw}, headers=H)
    assert r.status_code == 200, r.text


def test_everything_requires_a_session(cp):
    c, _, _, _ = cp
    c.cookies.clear()
    for method, path in [("get", "/cp/instances"), ("get", "/cp/audit"), ("get", "/cp/me"), ("post", "/cp/instances/x/verify"),
                         ("post", "/cp/instances"), ("post", "/cp/instances/x/upgrade"), ("post", "/cp/instances/x/decommission")]:
        assert getattr(c, method)(path, headers=H).status_code in (401, 422), path
    assert c.get("/cp/instances", headers=H).status_code == 401
    assert c.get("/").status_code == 200  # the page itself holds no data


def test_page_runs_under_its_own_strict_csp(cp):
    c, _, _, _ = cp
    r = c.get("/")
    assert "script-src 'self'" in r.headers["content-security-policy"] and "unsafe-inline" not in r.headers["content-security-policy"].split("style-src")[0]
    assert "<script>" not in r.text and '<script src="/static/app.js">' in r.text   # no inline script: it would be blocked
    js = c.get("/static/app.js")
    assert js.status_code == 200 and "javascript" in js.headers["content-type"] and "/cp/login" in js.text


def test_login_throttle_and_wrong_password(cp):
    c, cp_app, pw, _ = cp
    c.cookies.clear()
    cp_app._fail.clear()
    for _ in range(5):
        assert c.post("/cp/login", json={"user": "operator", "password": "nope"}, headers=H).status_code == 401
    assert c.post("/cp/login", json={"user": "operator", "password": pw}, headers=H).status_code == 429  # locked even for the right one
    cp_app._fail.clear()


def test_writes_need_the_custom_header_and_tampered_cookie_is_rejected(cp):
    c, cp_app, pw, _ = cp
    signin(c, cp_app, pw)
    assert c.post("/cp/instances/zzz/verify").status_code == 403           # no X-CP-Request
    good = c.cookies.get("cp_session")
    c.cookies.clear()
    c.cookies.set("cp_session", good[:-4] + "0000")
    assert c.get("/cp/me").status_code == 401
    c.cookies.clear()


def test_provision_list_verify_upgrade_decommission_flow_and_no_secret_leaks(cp):
    c, cp_app, pw, base = cp
    signin(c, cp_app, pw)
    r = c.post("/cp/instances", json={"slug": "acme", "name": "Acme Securities", "admin_email": "it@acme.example"}, headers=H)
    assert r.status_code == 201, r.text
    first_pw = r.json()["first_admin_password"]
    assert len(first_pw) >= 16
    env = (base / "acme" / ".env").read_text()
    secrets_ = [l.split("=", 1)[1] for l in env.splitlines() if l.startswith(("FIELD_ENCRYPTION_KEY=", "BLIND_INDEX_KEY=", "JWT_SECRET=", "DATABASE_URL="))]
    assert len(secrets_) == 4

    lst = c.get("/cp/instances", headers=H)
    assert lst.status_code == 200 and [i["slug"] for i in lst.json()] == ["acme"]
    assert lst.json()[0]["health"]["reachable"] is False
    blob = lst.text + c.get("/cp/instances/acme", headers=H).text + c.get("/cp/audit", headers=H).text
    audit_file = (base / "_control" / "audit.jsonl").read_text()
    for s in secrets_ + [first_pw]:
        assert s not in blob and s not in audit_file                         # nothing secret is ever listed or logged

    assert c.post("/cp/instances/acme/verify", headers=H).json() == {"ok": True, "message": "ok"}
    assert c.post("/cp/instances/acme/upgrade", json={}, headers=H).status_code == 422              # backup not confirmed
    assert c.post("/cp/instances/acme/upgrade", json={"confirm_backup": True}, headers=H).json()["ok"] is True

    assert c.post("/cp/instances/acme/decommission", json={"confirm_slug": "wrong"}, headers=H).status_code == 422
    d = c.post("/cp/instances/acme/decommission", json={"confirm_slug": "acme"}, headers=H)
    assert d.status_code == 200 and "NOT deleted" in d.json()["note"]
    assert c.get("/cp/instances", headers=H).json() == []
    archived = list((base / "_archived").glob("acme-*"))
    assert len(archived) == 1 and (archived[0] / "brokeriq.db").exists()      # data kept for the retention decision

    actions = [(a["action"], a["result"]) for a in c.get("/cp/audit", headers=H).json()]
    for want in [("provision", "ok"), ("verify", "ok"), ("upgrade", "ok"), ("decommission", "archived")]:
        assert want in actions


def test_input_validation_and_path_traversal(cp):
    c, cp_app, pw, _ = cp
    signin(c, cp_app, pw)
    ok = {"name": "X Firm", "admin_email": "a@b.example"}
    assert c.post("/cp/instances", json={**ok, "slug": "Bad Slug"}, headers=H).status_code == 422
    assert c.post("/cp/instances", json={**ok, "slug": "good-one", "database_url": "postgresql://x"}, headers=H).status_code == 422
    assert c.post("/cp/instances", json={**ok, "slug": "good-one", "admin_email": "nope"}, headers=H).status_code == 422
    for bad in ("%2e%2e", "..%2f..%2fetc", "_control"):
        assert c.post(f"/cp/instances/{bad}/verify", headers=H).status_code == 404


def test_duplicate_slug_conflicts(cp):
    c, cp_app, pw, _ = cp
    signin(c, cp_app, pw)
    body = {"slug": "dupe", "name": "Dupe Co", "admin_email": "a@dupe.example"}
    assert c.post("/cp/instances", json=body, headers=H).status_code == 201
    assert c.post("/cp/instances", json=body, headers=H).status_code == 409


def test_decommission_refused_while_instance_is_running(cp, monkeypatch):
    c, cp_app, pw, base = cp
    signin(c, cp_app, pw)
    monkeypatch.setattr(cp_app, "_probe", lambda m: {"reachable": True, "identity_ok": True})
    r = c.post("/cp/instances/dupe/decommission", json={"confirm_slug": "dupe"}, headers=H)
    assert r.status_code == 409 and (base / "dupe").exists()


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
