"""Operator console for dedicated instances.

  python scripts/control_plane.py init [--username admin]   # first admin account (temporary password shown ONCE)
  python scripts/control_plane.py run [--port 8900]         # serve the console on http://127.0.0.1:8900
  python scripts/control_plane.py reset-password <user>     # break-glass, needs shell access to this host (audited)
  python scripts/control_plane.py reset-mfa <user>          # break-glass: user re-enrols an authenticator at next sign-in
  python scripts/control_plane.py reset-sso <user>          # break-glass: drop SSO binding / SSO-only so password+MFA works again
Everyone signs in with password + authenticator app (TOTP). The first admin creates the other accounts in the console.
Binds to 127.0.0.1 by default; to expose it, put it behind your own TLS reverse proxy and VPN/IP allow-list and set
CP_SECURE_COOKIES=1. It is a separate service from every customer instance.
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "control-plane")]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["init", "run", "reset-password", "reset-mfa", "reset-sso"])
    ap.add_argument("user", nargs="?")
    ap.add_argument("--username", default="admin")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8900)
    a = ap.parse_args(argv)
    import cp_app as cp
    import cp_auth as auth
    try:
        if a.cmd == "init":
            auth.init_store() if not (auth.cp_dir() / "admin.json").exists() else None
            try:
                have = auth.list_all()
            except auth.AuthError:
                have = []
            if have:
                print(f"Already initialised with {len(have)} account(s): {', '.join(x['username'] for x in have)}.")
                return 0
            pw = auth.create(a.username, "admin", "cli")
            cp.audit("cli", "operator_created", a.username, "role=admin (init)")
            print(f"First admin created.\n  user: {a.username}\n  temporary password: {pw}\n"
                  "Sign in, choose a new password and enrol your authenticator app. The password is not shown again.")
            return 0
        if a.cmd in ("reset-password", "reset-mfa", "reset-sso"):
            if not a.user or not auth.get(a.user):
                print("Unknown operator.", file=sys.stderr)
                return 1
            if a.cmd == "reset-password":
                pw = auth.reset_password(a.user)
                cp.audit("cli", "operator_password_reset", a.user, "ok")
                print(f"Temporary password for {a.user}: {pw}\n(shown once; they must change it at next sign-in)")
            elif a.cmd == "reset-sso":
                auth.reset_sso(a.user)
                cp.audit("cli", "operator_sso_reset", a.user, "ok")
                print(f"SSO binding and SSO-only cleared for {a.user}.")
            else:
                auth.reset_mfa(a.user)
                cp.audit("cli", "operator_mfa_reset", a.user, "ok")
                print(f"MFA reset for {a.user}; they enrol a new authenticator at next sign-in.")
            return 0
    except auth.AuthError as e:
        print(str(e), file=sys.stderr)
        return 1
    import uvicorn
    uvicorn.run(cp.app, host=a.host, port=a.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
