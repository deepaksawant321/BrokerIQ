"""OIDC single sign-on for the control plane, exercised against a local mock identity provider that signs real RS256 ID tokens."""
import base64
import hashlib
import http.server
import json
import os
import sqlite3
import sys
import threading
import time
import urllib.parse

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from conftest import ROOT

sys.path.insert(0, str(ROOT / "control-plane"))
from test_control_plane import H, onboard, pw  # noqa: E402

CLIENT_ID, CLIENT_SECRET = "brokeriq-cp", "s3cret-value-for-tests"
REDIRECT = "http://localhost:8900/cp/sso/callback"


def _jwk(key, kid):
    d = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    return {**d, "kid": kid, "use": "sig", "alg": "RS256"}


class MockIdP:
    def __init__(self):
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.kid = "k1"
        self.codes, self.token_requests, self.discovery_issuer = {}, [], None
        outer = self

        class H_(http.server.BaseHTTPRequestHandler):
            def _send(self, code, obj):
                b = json.dumps(obj).encode()
                self.send_response(code); self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

            def do_GET(self):
                if self.path.endswith("/.well-known/openid-configuration"):
                    return self._send(200, {"issuer": outer.discovery_issuer or outer.issuer, "authorization_endpoint": outer.issuer + "/authorize",
                                            "token_endpoint": outer.issuer + "/token", "jwks_uri": outer.issuer + "/jwks"})
                if self.path == "/jwks":
                    return self._send(200, {"keys": [_jwk(outer.key, outer.kid)]})
                self._send(404, {})

            def do_POST(self):
                form = dict(urllib.parse.parse_qsl(self.rfile.read(int(self.headers["Content-Length"])).decode()))
                outer.token_requests.append({"form": form, "auth": self.headers.get("Authorization")})
                grant = outer.codes.pop(form.get("code"), None)  # single use
                if not grant or form.get("redirect_uri") != REDIRECT:
                    return self._send(400, {"error": "invalid_grant"})
                chal = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest()).decode().rstrip("=")
                if chal != grant["challenge"]:
                    return self._send(400, {"error": "invalid_grant", "error_description": "PKCE"})
                self._send(200, {"access_token": "opaque", "token_type": "Bearer", "id_token": grant["token"]})

            def log_message(self, *a): pass

        self.srv = http.server.HTTPServer(("127.0.0.1", 0), H_)
        self.issuer = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def claims(self, nonce_value, **over):
        now = int(time.time())
        c = {"iss": self.issuer, "aud": CLIENT_ID, "sub": "idp-user-1", "iat": now, "exp": now + 300, "nonce": nonce_value,
             "email": "priya@firm.example", "email_verified": True}
        c.update(over)
        return {k: v for k, v in c.items() if v is not None}

    def authorize(self, url, over=None, *, key=None, alg="RS256", kid=None, headers=None):
        """What the IdP does after the user authenticates: returns (code, state) and remembers the token it will mint."""
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))
        assert q["code_challenge_method"] == "S256" and q["response_type"] == "code" and q["client_id"] == CLIENT_ID
        claims = self.claims(q["nonce"], **(over or {}))
        if alg == "none":
            tok = base64.urlsafe_b64encode(b'{"alg":"none","typ":"JWT"}').decode().rstrip("=") + "." + \
                base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=") + "."
        elif alg.startswith("HS"):
            tok = jwt.encode(claims, "shared-secret-shared-secret-123456", algorithm=alg, headers={"kid": self.kid})
        else:
            tok = jwt.encode(claims, key or self.key, algorithm=alg, headers={"kid": kid or self.kid, **(headers or {})})
        code = "code-" + os.urandom(6).hex()
        self.codes[code] = {"challenge": q["code_challenge"], "token": tok}
        return code, q["state"]


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    base = tmp_path_factory.mktemp("cp_sso")
    os.environ["BROKERIQ_INSTANCES_DIR"] = str(base)
    import cp_app, cp_auth, cp_sso
    cp_auth.init_store()
    cp_auth.ITERS = 2000
    idp = MockIdP()
    admin, _, _ = onboard(cp_app, cp_auth, "root1", "admin")
    yield cp_app, cp_auth, cp_sso, idp, admin, base
    idp.srv.shutdown()
    os.environ.pop("BROKERIQ_INSTANCES_DIR", None)


@pytest.fixture(autouse=True)
def sso_env(monkeypatch, env):
    cp_app, cp_auth, cp_sso, idp, admin, base = env
    monkeypatch.setenv("CP_SSO_ISSUER", idp.issuer)
    monkeypatch.setenv("CP_SSO_CLIENT_ID", CLIENT_ID)
    monkeypatch.setenv("CP_SSO_CLIENT_SECRET", CLIENT_SECRET)
    monkeypatch.setenv("CP_SSO_REDIRECT_URI", REDIRECT)
    monkeypatch.setenv("CP_SSO_NAME", "Test IdP")
    for k in ("CP_SSO_REQUIRE_AMR", "CP_SSO_TRUST_UNVERIFIED_EMAIL", "CP_SSO_CLIENT_SECRET_FILE", "CP_SSO_SCOPES"):
        monkeypatch.delenv(k, raising=False)
    cp_sso.clear_cache()
    idp.key_backup, idp.discovery_issuer = idp.key, None
    idp.kid = "k1"
    yield
    idp.key = idp.key_backup


def new_operator(env, username, role="operator", sso_email="priya@firm.example", only=False):
    cp_app, auth, _, _, admin, _ = env
    body = {"username": username, "role": role, "sso_email": sso_email}
    r = admin.post("/cp/operators", json=body, headers=H)
    assert r.status_code == 201, r.text
    if only:
        assert admin.patch(f"/cp/operators/{username}", json={"sso_only": True}, headers=H).status_code == 200
    return username


def person(env, tag, role="operator"):
    """A pre-registered operator plus the identity claims that IdP would send for them."""
    new_operator(env, f"u-{tag}", role, f"{tag}@firm.example")
    return {"sub": f"sub-{tag}", "email": f"{tag}@firm.example"}


def attempt(env, over=None, *, tweak_state=None, drop_cookie=False, **kw):
    cp_app, _, _, idp, _, _ = env
    c = TestClient(cp_app.app)
    cp_app._fail.clear()
    r = c.get("/cp/sso/start", follow_redirects=False)
    assert r.status_code == 302, r.text
    code, state = idp.authorize(r.headers["location"], over, **kw)
    if drop_cookie:
        c.cookies.clear()
    cb = c.get(f"/cp/sso/callback?code={code}&state={tweak_state or state}", follow_redirects=False)
    return c, cb, (code, state)


def ok(cb):
    return cb.status_code == 303 and cb.headers["location"] == "/"


def err(cb, code):
    return cb.status_code == 303 and cb.headers["location"] == f"/?sso_error={code}"


def test_not_configured_means_no_sso(env, monkeypatch):
    cp_app, *_ = env
    monkeypatch.delenv("CP_SSO_ISSUER")
    c = TestClient(cp_app.app)
    assert c.get("/cp/sso/config").json() == {"enabled": False, "name": None}
    assert c.get("/cp/sso/start", follow_redirects=False).status_code == 404


def test_start_builds_a_pkce_authorization_request_with_a_lax_httponly_state_cookie(env):
    cp_app, _, _, idp, _, _ = env
    r = TestClient(cp_app.app).get("/cp/sso/start", follow_redirects=False)
    u = urllib.parse.urlparse(r.headers["location"])
    q = dict(urllib.parse.parse_qsl(u.query))
    assert (u.scheme + "://" + u.netloc) == idp.issuer and u.path == "/authorize"
    assert q["redirect_uri"] == REDIRECT and q["scope"] == "openid email profile" and len(q["state"]) >= 24 and len(q["nonce"]) >= 24
    assert "client_secret" not in r.headers["location"] and q["code_challenge_method"] == "S256"
    sc = r.headers["set-cookie"].lower()
    assert "cp_sso=" in sc and "httponly" in sc and "samesite=lax" in sc and "path=/cp/sso" in sc
    assert TestClient(cp_app.app).get("/cp/sso/config").json() == {"enabled": True, "name": "Test IdP"}


def test_happy_path_binds_on_first_login_then_uses_sub_only(env):
    cp_app, auth, _, idp, admin, base = env
    new_operator(env, "priya", "operator")
    assert auth.public(auth.get("priya"))["sso_bound"] is False
    c, cb, (code, _) = attempt(env)
    assert ok(cb)
    assert c.get("/cp/me", headers=H).json() == {"user": "priya", "role": "operator"}      # a normal session, role from the console
    req = idp.token_requests[-1]
    assert req["form"]["grant_type"] == "authorization_code" and req["form"]["code_verifier"] and req["form"]["client_id"] == CLIENT_ID
    assert "client_secret" not in req["form"]                                                 # secret goes in the Basic header only
    assert base64.b64decode(req["auth"].split()[1]).decode() == f"{CLIENT_ID}:{CLIENT_SECRET}"
    assert auth.public(auth.get("priya"))["sso_bound"] is True
    # later: the e-mail changes at the IdP, the person (sub) is the same -> still recognised
    c2, cb2, _ = attempt(env, {"email": "someone.else@firm.example"})
    assert ok(cb2) and c2.get("/cp/me", headers=H).json()["user"] == "priya"
    # a *different* person who now owns the old e-mail must not take over the bound account
    _, cb3, _ = attempt(env, {"sub": "idp-user-2"})
    assert err(cb3, "denied")
    rows = [json.loads(l) for l in (base / "_control" / "audit.jsonl").read_text().splitlines()]
    assert any(r["action"] == "sso_bound" and r["actor"] == "priya" for r in rows)
    assert any(r["action"] == "login" and r["result"] == "ok (sso)" and r["actor"] == "priya" for r in rows)


def test_unknown_identity_is_refused_and_nothing_is_created(env):
    cp_app, auth, _, _, admin, _ = env
    before = len(auth.list_all())
    c, cb, _ = attempt(env, {"sub": "stranger", "email": "stranger@evil.example"})
    assert err(cb, "not_linked") and c.get("/cp/me", headers=H).status_code == 401
    assert len(auth.list_all()) == before                                                    # no just-in-time provisioning


def test_unverified_email_cannot_bind_unless_explicitly_trusted(env, monkeypatch):
    new_operator(env, "vera", "viewer", "vera@firm.example")
    _, cb, _ = attempt(env, {"sub": "v1", "email": "vera@firm.example", "email_verified": False})
    assert err(cb, "not_linked")
    _, cb, _ = attempt(env, {"sub": "v1", "email": "vera@firm.example", "email_verified": None})
    assert err(cb, "not_linked")
    monkeypatch.setenv("CP_SSO_TRUST_UNVERIFIED_EMAIL", "1")
    _, cb, _ = attempt(env, {"sub": "v1", "email": "vera@firm.example", "email_verified": None})
    assert ok(cb)


CASES = [
    ("wrong audience", {"aud": "another-app"}, {}),
    ("wrong issuer", {"iss": "http://127.0.0.1:1"}, {}),
    ("expired", {"exp": int(time.time()) - 3600, "iat": int(time.time()) - 7200}, {}),
    ("wrong nonce", {"nonce": "attacker-chosen"}, {}),
    ("missing sub", {"sub": None}, {}),
    ("unsigned (alg none)", {}, {"alg": "none"}),
    ("HMAC algorithm confusion", {}, {"alg": "HS256"}),
    ("signed by another key", {}, {"key": "other"}),
    ("unknown key id", {}, {"kid": "nope"}),
    ("multi-audience without matching azp", {"aud": [CLIENT_ID, "other"], "azp": "other"}, {}),
]


@pytest.mark.parametrize("i", range(len(CASES)))
def test_forged_or_invalid_id_tokens_are_rejected(env, i):
    name, over, kw = CASES[i]
    who = person(env, f"forge{i}")
    kw = {**kw, **({"key": rsa.generate_private_key(public_exponent=65537, key_size=2048)} if kw.get("key") == "other" else {})}
    c, cb, _ = attempt(env, {**who, **over}, **kw)
    assert err(cb, "bad_token"), name
    assert c.get("/cp/me", headers=H).status_code == 401


def test_state_must_match_the_cookie_and_the_callback_cannot_be_replayed(env):
    cp_app, auth, _, idp, _, _ = env
    who = person(env, "state1")
    _, cb, _ = attempt(env, who, tweak_state="attacker-state")
    assert err(cb, "failed")
    _, cb, _ = attempt(env, who, drop_cookie=True)                                          # login CSRF: no state cookie at all
    assert err(cb, "expired")
    c, first, (code, state) = attempt(env, who)
    assert ok(first)
    cookie_free = c.get(f"/cp/sso/callback?code={code}&state={state}", follow_redirects=False)  # state cookie was consumed
    assert err(cookie_free, "expired")


def test_authorization_code_is_single_use_at_the_idp(env):
    cp_app, auth, _, idp, _, _ = env
    who = person(env, "replay1")
    c = TestClient(cp_app.app)
    cp_app._fail.clear()
    r = c.get("/cp/sso/start", follow_redirects=False)
    code, state = idp.authorize(r.headers["location"], who)
    saved_cookie = c.cookies.get("cp_sso")
    assert ok(c.get(f"/cp/sso/callback?code={code}&state={state}", follow_redirects=False))
    c.cookies.set("cp_sso", saved_cookie, path="/cp/sso")                                   # attacker replays everything they captured
    assert err(c.get(f"/cp/sso/callback?code={code}&state={state}", follow_redirects=False), "idp_error")


def test_idp_error_response_and_missing_code(env):
    cp_app, *_ = env
    c = TestClient(cp_app.app)
    c.get("/cp/sso/start", follow_redirects=False)
    assert err(c.get("/cp/sso/callback?error=access_denied&error_description=<script>", follow_redirects=False), "denied")
    c.get("/cp/sso/start", follow_redirects=False)
    assert err(c.get("/cp/sso/callback", follow_redirects=False), "failed")


def test_deactivated_operator_cannot_sign_in_via_sso(env):
    cp_app, auth, _, _, admin, _ = env
    new_operator(env, "gone1", "operator", "gone@firm.example")
    assert admin.patch("/cp/operators/gone1", json={"active": False}, headers=H).status_code == 200
    c, cb, _ = attempt(env, {"sub": "g1", "email": "gone@firm.example"})
    assert err(cb, "denied") and c.get("/cp/me", headers=H).status_code == 401


def test_roles_and_groups_from_the_idp_are_ignored(env):
    new_operator(env, "lowly", "viewer", "lowly@firm.example")
    c, cb, _ = attempt(env, {"sub": "l1", "email": "lowly@firm.example", "roles": ["admin"], "groups": ["cp-admins"], "role": "admin"})
    assert ok(cb) and c.get("/cp/me", headers=H).json() == {"user": "lowly", "role": "viewer"}
    assert c.post("/cp/instances/x/verify", headers=H).status_code == 403


def test_required_amr_is_enforced(env, monkeypatch):
    new_operator(env, "amr1", "operator", "amr@firm.example")
    monkeypatch.setenv("CP_SSO_REQUIRE_AMR", "mfa,hwk")
    _, cb, _ = attempt(env, {"sub": "a1", "email": "amr@firm.example"})
    assert err(cb, "mfa_required")
    _, cb, _ = attempt(env, {"sub": "a1", "email": "amr@firm.example", "amr": ["pwd"]})
    assert err(cb, "mfa_required")
    _, cb, _ = attempt(env, {"sub": "a1", "email": "amr@firm.example", "amr": ["pwd", "mfa"]})
    assert ok(cb)


def test_signing_key_rotation_is_picked_up(env):
    cp_app, auth, cp_sso, idp, _, _ = env
    who = person(env, "rot1")
    _, cb, _ = attempt(env, who)
    assert ok(cb)                                                                            # JWKS now cached with k1
    idp.key, idp.kid = rsa.generate_private_key(public_exponent=65537, key_size=2048), "k2"
    _, cb, _ = attempt(env, who)
    assert ok(cb)                                                                            # unknown kid -> JWKS refetched once


def test_sso_only_blocks_passwords_and_has_guards(env):
    cp_app, auth, _, idp, admin, base = env
    new_operator(env, "sso-only", "operator", "only@firm.example", only=True)
    c = TestClient(cp_app.app)
    cp_app._fail.clear()
    tmp = auth.reset_password("sso-only")                                                   # a valid password exists...
    assert c.post("/cp/login", json={"user": "sso-only", "password": tmp}, headers=H).status_code == 403   # ...but is useless
    assert c.post("/cp/login", json={"user": "sso-only", "password": "wrong-wrong-wrong"}, headers=H).status_code == 401
    _, cb, _ = attempt(env, {"sub": "o1", "email": "only@firm.example"})
    assert ok(cb)                                                                            # SSO still works
    assert admin.patch("/cp/operators/root1", json={"sso_only": True}, headers=H).status_code == 409         # not on yourself
    assert admin.patch("/cp/operators/root1", json={"sso_email": "root@firm.example"}, headers=H).status_code == 200
    assert admin.get("/cp/me", headers=H).status_code == 200                                 # setting your own e-mail keeps your session
    auth.create("plain2", "viewer", "cli")
    assert admin.patch("/cp/operators/plain2", json={"sso_only": True}, headers=H).status_code == 422       # needs an e-mail first
    assert admin.patch("/cp/operators/plain2", json={"sso_email": "only@firm.example"}, headers=H).status_code == 422  # e-mail already used
    auth.reset_sso("sso-only")                                                               # break-glass
    cp_app._fail.clear()
    assert c.post("/cp/login", json={"user": "sso-only", "password": tmp}, headers=H).json() == {"next": "change_password"}


def test_changing_the_sso_email_drops_the_binding(env):
    cp_app, auth, _, _, admin, _ = env
    new_operator(env, "move1", "operator", "move@firm.example")
    assert ok(attempt(env, {"sub": "m1", "email": "move@firm.example"})[1])
    assert auth.public(auth.get("move1"))["sso_bound"]
    assert admin.patch("/cp/operators/move1", json={"sso_email": "move2@firm.example"}, headers=H).status_code == 200
    assert not auth.public(auth.get("move1"))["sso_bound"]
    assert err(attempt(env, {"sub": "m1", "email": "move@firm.example"})[1], "not_linked")  # old identity no longer works
    assert admin.patch("/cp/operators/move1", json={"sso_email": ""}, headers=H).status_code == 200
    assert auth.public(auth.get("move1"))["sso_email"] is None


def test_misconfiguration_is_refused_safely(env, monkeypatch):
    cp_app, _, cp_sso, idp, _, _ = env
    monkeypatch.setenv("CP_SSO_ISSUER", "http://idp.example.com")                           # plain http, not loopback
    assert TestClient(cp_app.app).get("/cp/sso/config").json()["enabled"] is False
    monkeypatch.setenv("CP_SSO_ISSUER", idp.issuer)
    monkeypatch.setenv("CP_SSO_CLIENT_SECRET_FILE", "x")
    assert TestClient(cp_app.app).get("/cp/sso/config").json()["enabled"] is False          # both secret sources set = ambiguous
    monkeypatch.delenv("CP_SSO_CLIENT_SECRET_FILE")
    monkeypatch.delenv("CP_SSO_REDIRECT_URI")
    assert TestClient(cp_app.app).get("/cp/sso/config").json()["enabled"] is False
    monkeypatch.setenv("CP_SSO_REDIRECT_URI", REDIRECT)
    idp.discovery_issuer = "https://someone-else.example"                                    # discovery document for a different issuer
    cp_sso.clear_cache()
    r = TestClient(cp_app.app).get("/cp/sso/start", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/?sso_error=idp_error"


def test_unreachable_idp_fails_closed(env, monkeypatch):
    cp_app, *_ = env
    monkeypatch.setenv("CP_SSO_ISSUER", "http://127.0.0.1:1")
    r = TestClient(cp_app.app).get("/cp/sso/start", follow_redirects=False)
    assert r.headers["location"] == "/?sso_error=idp_unreachable"


def test_audit_and_listing_never_contain_tokens_codes_or_emails(env):
    cp_app, auth, _, idp, admin, base = env
    audit_text = (base / "_control" / "audit.jsonl").read_text()
    assert "eyJ" not in audit_text and "code-" not in audit_text and "@firm.example" not in audit_text and CLIENT_SECRET not in audit_text
    assert '"sso_email": "set"' in audit_text.replace('\\"', '"') or "sso_email" in audit_text
    assert any(json.loads(l)["action"] == "sso_failed" for l in audit_text.splitlines())


def test_old_operator_database_gains_sso_columns(tmp_path, monkeypatch):
    monkeypatch.setenv("BROKERIQ_INSTANCES_DIR", str(tmp_path))
    import cp_auth
    d = tmp_path / "_control"
    d.mkdir()
    db = sqlite3.connect(d / "operators.db")
    old = cp_auth._SCHEMA.split(",\n sso_email")[0] + ")"
    db.execute(old)
    db.execute("INSERT INTO operators(username,role,pw_salt,pw_hash,pw_iters,created_at,created_by) VALUES('old','admin','00','00',1,'t','x')")
    db.commit(); db.close()
    row = cp_auth.get("old")
    assert row["sso_only"] == 0 and row["sso_sub"] is None and cp_auth.public(row)["sso_bound"] is False


def test_page_offers_the_sso_button_and_explains_errors(env):
    cp_app, *_ = env
    c = TestClient(cp_app.app)
    html, js = c.get("/").text, c.get("/static/app.js").text
    assert 'id="ssoBtn"' in html and 'href="/cp/sso/start"' in html and "<script>" not in html
    assert "sso_error" in js and "not_linked" in js and "/cp/sso/config" in js
