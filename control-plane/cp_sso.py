"""OpenID Connect single sign-on for the control plane (authorization-code flow + PKCE, confidential or public client).

Configuration (environment, read per request; nothing is stored on disk):
  CP_SSO_ISSUER         https://login.example.com/<tenant>      (discovery: <issuer>/.well-known/openid-configuration)
  CP_SSO_CLIENT_ID      client id registered with the identity provider
  CP_SSO_CLIENT_SECRET  or CP_SSO_CLIENT_SECRET_FILE            (omit both for a public client; PKCE is always used)
  CP_SSO_REDIRECT_URI   exactly the callback registered at the IdP, e.g. https://cp.example.com/cp/sso/callback
  CP_SSO_NAME           button label (default "SSO")
  CP_SSO_SCOPES         default "openid email profile"
  CP_SSO_REQUIRE_AMR    optional comma list: the ID token's `amr` must contain one of these (e.g. "mfa")
  CP_SSO_TRUST_UNVERIFIED_EMAIL  "1" to bind accounts by an e-mail the IdP does not flag as verified (e.g. Microsoft Entra
                        omits email_verified). Only safe when the IdP is your own single-tenant directory.

Security properties
* state + nonce + PKCE verifier live in a signed httpOnly SameSite=Lax cookie that is deleted on first use.
* ID token: signature checked against the issuer's JWKS (asymmetric algorithms only; `none`/HS* refused), `iss` exact,
  `aud` contains our client id (and `azp` matches when several), `exp`/`iat` present, nonce matches, 60 s clock leeway.
* An identity is `issuer + sub`. It is bound to an existing operator account the first time that person signs in, by a
  *verified* e-mail an admin pre-registered on the account. After binding, only `sub` is used (e-mail changes/reuse at the IdP
  cannot take over the account). There is NO automatic account creation and roles are NOT taken from the IdP.
* Discovery/JWKS/token endpoints must be https (loopback http is allowed for development) and never follow redirects.
"""
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from base64 import b64encode, urlsafe_b64encode
from hashlib import sha256
from pathlib import Path
from secrets import token_urlsafe

import jwt

ALLOWED_ALGS = {"RS256", "RS384", "RS512", "ES256", "ES384", "PS256"}
LEEWAY = 60
_cache: dict = {}


class SSOError(Exception):
    """`code` is safe to show to the user; `detail` goes to the audit log (never contains tokens)."""
    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or code)
        self.code, self.detail = code, detail or code


def _loopback(url: str) -> bool:
    return urllib.parse.urlparse(url).hostname in ("localhost", "127.0.0.1", "::1")


def _require_https(url: str, what: str) -> None:
    if not (url.startswith("https://") or (url.startswith("http://") and _loopback(url))):
        raise SSOError("misconfigured", f"{what} must be https")


def config() -> dict | None:
    iss, cid = os.environ.get("CP_SSO_ISSUER", "").strip(), os.environ.get("CP_SSO_CLIENT_ID", "").strip()
    if not (iss and cid):
        return None
    sec, sec_file = os.environ.get("CP_SSO_CLIENT_SECRET", ""), os.environ.get("CP_SSO_CLIENT_SECRET_FILE", "")
    if sec and sec_file:
        raise SSOError("misconfigured", "set only one of CP_SSO_CLIENT_SECRET / _FILE")
    if sec_file:
        sec = Path(sec_file).read_text(encoding="utf-8").strip()
    redirect = os.environ.get("CP_SSO_REDIRECT_URI", "").strip()
    if not redirect:
        raise SSOError("misconfigured", "CP_SSO_REDIRECT_URI is required")
    _require_https(iss, "CP_SSO_ISSUER")
    _require_https(redirect, "CP_SSO_REDIRECT_URI")
    return {"issuer": iss, "client_id": cid, "client_secret": sec or None, "redirect_uri": redirect,
            "name": os.environ.get("CP_SSO_NAME", "SSO")[:40] or "SSO",
            "scopes": os.environ.get("CP_SSO_SCOPES", "openid email profile"),
            "trust_email": os.environ.get("CP_SSO_TRUST_UNVERIFIED_EMAIL") == "1",
            "require_amr": [a.strip() for a in os.environ.get("CP_SSO_REQUIRE_AMR", "").split(",") if a.strip()]}


# ---------------------------------------------------------------- HTTP (no redirects, bounded, timeouts)
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def _http(url: str, data: dict | None = None, headers: dict | None = None) -> dict:
    _require_https(url, "identity provider endpoint")
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, headers={"Accept": "application/json", **(headers or {})})
    try:
        with _opener.open(req, timeout=6) as r:
            raw = r.read(1_000_001)
    except urllib.error.HTTPError as e:
        raise SSOError("idp_error", f"{url.split('?')[0]} returned HTTP {e.code}")
    except (urllib.error.URLError, OSError) as e:
        raise SSOError("idp_unreachable", f"{url.split('?')[0]}: {type(e).__name__}")
    if len(raw) > 1_000_000:
        raise SSOError("idp_error", "response too large")
    try:
        return json.loads(raw)
    except ValueError:
        raise SSOError("idp_error", "response was not JSON")


def clear_cache() -> None:
    _cache.clear()


def discovery(cfg: dict) -> dict:
    hit = _cache.get(("disc", cfg["issuer"]))
    if hit and hit[0] > time.time():
        return hit[1]
    doc = _http(cfg["issuer"].rstrip("/") + "/.well-known/openid-configuration")
    if doc.get("issuer") != cfg["issuer"]:
        raise SSOError("idp_error", "discovery issuer does not match CP_SSO_ISSUER")
    for k in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
        if not doc.get(k):
            raise SSOError("idp_error", f"discovery document lacks {k}")
        _require_https(doc[k], k)
    _cache[("disc", cfg["issuer"])] = (time.time() + 3600, doc)
    return doc


def _jwk_for(cfg: dict, kid: str | None):
    for attempt in (0, 1):  # a second pass re-fetches the key set once, to survive key rotation
        key = ("jwks", cfg["issuer"])
        hit = _cache.get(key)
        if not hit or attempt == 1:
            hit = (0, _http(discovery(cfg)["jwks_uri"]))
            _cache[key] = (time.time() + 3600, hit[1])
        keys = [k for k in _cache[key][1].get("keys", []) if k.get("use", "sig") == "sig"]
        match = [k for k in keys if k.get("kid") == kid] if kid else (keys if len(keys) == 1 else [])
        if match:
            return jwt.PyJWK(match[0]).key
    raise SSOError("bad_token", "signing key not found in the issuer's JWKS")


# ---------------------------------------------------------------- flow
def _b64(b: bytes) -> str:
    return urlsafe_b64encode(b).decode().rstrip("=")


def start(cfg: dict) -> tuple[str, dict]:
    """Returns (authorization URL, secrets to keep in the state cookie)."""
    verifier, state, nonce = token_urlsafe(48), token_urlsafe(24), token_urlsafe(24)
    q = {"response_type": "code", "client_id": cfg["client_id"], "redirect_uri": cfg["redirect_uri"], "scope": cfg["scopes"],
         "state": state, "nonce": nonce, "code_challenge": _b64(sha256(verifier.encode()).digest()), "code_challenge_method": "S256"}
    base = discovery(cfg)["authorization_endpoint"]
    return base + ("&" if "?" in base else "?") + urllib.parse.urlencode(q), {"state": state, "nonce": nonce, "verifier": verifier}


def complete(cfg: dict, code: str, saved: dict) -> dict:
    """Exchange the code, validate the ID token, return its claims. Raises SSOError."""
    form = {"grant_type": "authorization_code", "code": code, "redirect_uri": cfg["redirect_uri"],
            "client_id": cfg["client_id"], "code_verifier": saved["verifier"]}
    headers = {}
    if cfg["client_secret"]:
        pair = f"{urllib.parse.quote(cfg['client_id'], safe='')}:{urllib.parse.quote(cfg['client_secret'], safe='')}"
        headers["Authorization"] = "Basic " + b64encode(pair.encode()).decode()  # RFC 6749 2.3.1: standard base64
    tok = _http(discovery(cfg)["token_endpoint"], form, headers)
    raw = tok.get("id_token")
    if not raw:
        raise SSOError("bad_token", "token response has no id_token")
    return validate_id_token(cfg, raw, saved["nonce"])


def validate_id_token(cfg: dict, raw: str, nonce: str) -> dict:
    try:
        hdr = jwt.get_unverified_header(raw)
    except jwt.PyJWTError:
        raise SSOError("bad_token", "unparseable id_token")
    if hdr.get("alg") not in ALLOWED_ALGS:
        raise SSOError("bad_token", f"algorithm {hdr.get('alg')!r} is not accepted")
    key = _jwk_for(cfg, hdr.get("kid"))
    try:
        claims = jwt.decode(raw, key, algorithms=[hdr["alg"]], audience=cfg["client_id"], issuer=cfg["issuer"], leeway=LEEWAY,
                            options={"require": ["exp", "iat", "iss", "aud", "sub"]})
    except jwt.PyJWTError as e:
        raise SSOError("bad_token", f"id_token rejected: {type(e).__name__}")
    if not isinstance(claims.get("sub"), str) or not claims["sub"]:
        raise SSOError("bad_token", "id_token has no usable sub")
    if claims.get("nonce") != nonce:
        raise SSOError("bad_token", "nonce mismatch")
    aud = claims["aud"]
    if isinstance(aud, list) and len(aud) > 1 and claims.get("azp") != cfg["client_id"]:
        raise SSOError("bad_token", "azp does not match for a multi-audience token")
    if cfg["require_amr"] and not set(cfg["require_amr"]) & set(claims.get("amr") or []):
        raise SSOError("mfa_required", f"amr {claims.get('amr')} lacks any of {cfg['require_amr']}")
    return claims
