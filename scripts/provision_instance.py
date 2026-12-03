"""Provision a dedicated BrokerIQ instance for one customer firm.

  python scripts/provision_instance.py acme --name "Acme Securities" --admin-email it@acme.example
  python scripts/provision_instance.py acme --name "Acme Securities" --admin-email it@acme.example \
         --database-url "mssql+pyodbc:///?odbc_connect=..."        # an EMPTY database your DBA created

Creates instances/<slug>/ holding: .env (unique keys + secrets, owner-only), instance.json (non-secret metadata),
credentials.txt (first admin password, owner-only), docker-compose.yml (own project, ports and volumes). Then applies
migrations to that instance's database, stamps it with the instance identity and creates the first admin.
Nothing is shared between instances: keys, database, recordings and ports are all per instance.
Not touched here: DNS/TLS, the database server itself, backups - see docs/DEPLOYMENT_GUIDE.md.
"""
import argparse
import json
import os
import re
import secrets
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SLUG = re.compile(r"^[a-z][a-z0-9-]{1,30}[a-z0-9]$")
FIRST_API_PORT, FIRST_UI_PORT = 8100, 3100


def instances_dir() -> Path:
    return Path(os.environ.get("BROKERIQ_INSTANCES_DIR") or ROOT / "instances")


def _private(path: Path) -> None:
    try:
        os.chmod(path, 0o600)  # best effort (no-op semantics on Windows: rely on the folder's ACL)
    except OSError:
        pass


def next_ports(base: Path) -> tuple[int, int]:
    used_api, used_ui = set(), set()
    for f in base.glob("*/instance.json"):
        d = json.loads(f.read_text(encoding="utf-8"))
        used_api.add(d["api_port"]); used_ui.add(d["ui_port"])
    api, ui = FIRST_API_PORT, FIRST_UI_PORT
    while api in used_api: api += 1
    while ui in used_ui: ui += 1
    return api, ui


def _fernet_key() -> str:
    from cryptography.fernet import Fernet
    return Fernet.generate_key().decode()


def compose_text(slug: str, api: int, ui: int) -> str:
    return f"""# Generated for instance '{slug}'. UNTESTED in this repository's build environment (Docker unavailable) - review first.
name: brokeriq-{slug}
services:
  backend:
    build: {{ context: ../.., dockerfile: docker/backend.Dockerfile }}
    env_file: .env
    ports: ["{api}:8000"]
    volumes: [recordings:/app/data/recordings]
    restart: unless-stopped
  frontend:
    build: {{ context: ../.., dockerfile: docker/frontend.Dockerfile }}
    environment: {{ NEXT_PUBLIC_API_URL: "http://localhost:{api}/api" }}
    depends_on: [backend]
    ports: ["{ui}:3000"]
    restart: unless-stopped
volumes: {{ recordings: {{}} }}
"""


def provision(slug: str, name: str, admin_email: str, database_url: str | None = None, environment: str = "prod") -> Path:
    if not SLUG.match(slug):
        raise SystemExit("slug must be 3-32 chars: lowercase letters, digits and '-', starting with a letter")
    base = instances_dir()
    d = base / slug
    if d.exists():
        raise SystemExit(f"instance '{slug}' already exists at {d}")
    base.mkdir(parents=True, exist_ok=True)
    api, ui = next_ports(base)
    instance_id = f"{slug}-{secrets.token_hex(4)}"
    db_url = database_url or f"sqlite:///{(d / 'brokeriq.db').as_posix()}"
    admin_pw = secrets.token_urlsafe(16)
    d.mkdir()
    env = {
        "INSTANCE_ID": instance_id, "INSTANCE_NAME": name, "ENVIRONMENT": environment, "DATABASE_URL": db_url,
        "FIELD_ENCRYPTION_KEY": _fernet_key(), "BLIND_INDEX_KEY": secrets.token_urlsafe(48),
        "JWT_SECRET": secrets.token_urlsafe(48),
        "RECORDINGS_DIR": str(d / "recordings"),
        "LLM_PROVIDER": "mock", "STT_PROVIDER": "mock", "MESSAGING_PROVIDER": "mock",
    }
    envfile = d / ".env"
    envfile.write_text("# Secrets for this instance only. Back up with the database; losing FIELD_ENCRYPTION_KEY = data loss.\n"
                       + "".join(f"{k}={v}\n" for k, v in env.items()), encoding="utf-8")
    _private(envfile)
    (d / "instance.json").write_text(json.dumps({
        "slug": slug, "instance_id": instance_id, "name": name, "environment": environment, "api_port": api, "ui_port": ui,
        "database": "sqlite" if database_url is None else "external",
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}, indent=2), encoding="utf-8")
    (d / "docker-compose.yml").write_text(compose_text(slug, api, ui), encoding="utf-8")

    run_env = {**os.environ, **env, "BOOTSTRAP_ADMIN_PASSWORD": admin_pw}
    for k in ("FIELD_ENCRYPTION_KEY_FILE", "FIELD_ENCRYPTION_KEY_COMMAND", "BLIND_INDEX_KEY_FILE", "BLIND_INDEX_KEY_COMMAND",
              "JWT_SECRET_FILE", "JWT_SECRET_COMMAND"):
        run_env.pop(k, None)  # the operator's shell must never leak another source into this instance
    steps = [([sys.executable, "-m", "alembic", "upgrade", "head"], ROOT),
             ([sys.executable, "-m", "app.bootstrap", "--admin-email", admin_email], ROOT / "backend")]
    for cmd, cwd in steps:
        r = subprocess.run(cmd, cwd=cwd, env=run_env, capture_output=True, text=True)
        if r.returncode:
            sys.stderr.write(r.stdout[-2000:] + r.stderr[-2000:])
            raise SystemExit(f"provisioning failed at: {' '.join(cmd[2:5])}; fix and remove {d} before retrying "
                             "(an external database must be emptied first)")
    cred = d / "credentials.txt"
    cred.write_text(f"Instance {instance_id} ({name})\nfirst admin: {admin_email}\npassword: {admin_pw}\n"
                    "Sign in, then create named staff accounts and retire this shared first-login.\n", encoding="utf-8")
    _private(cred)
    return d


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("slug")
    ap.add_argument("--name", required=True)
    ap.add_argument("--admin-email", required=True)
    ap.add_argument("--database-url", help="EMPTY database for this instance (default: a SQLite file in the instance folder)")
    ap.add_argument("--environment", default="prod", choices=["prod", "staging"])
    a = ap.parse_args(argv)
    d = provision(a.slug, a.name, a.admin_email, a.database_url, a.environment)
    print(f"Instance provisioned: {d}\n  first admin login is in {d / 'credentials.txt'}\n"
          f"  start: python scripts/instances.py run {a.slug}   (or docker compose -f {d / 'docker-compose.yml'} up --build)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
