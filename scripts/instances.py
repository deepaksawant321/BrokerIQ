"""Fleet operations for dedicated instances.

  python scripts/instances.py list                 # slug, id, ports, database kind
  python scripts/instances.py upgrade [slug]       # alembic upgrade head for one instance or all (back up first!)
  python scripts/instances.py verify [slug]        # identity + key check for one or all instances
  python scripts/instances.py run <slug>           # run that instance's API locally on its port (foreground)
Each command runs in a child process with ONLY that instance's .env, so instances never see each other's secrets.
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from provision_instance import ROOT, instances_dir  # noqa: E402

_STRIP = {"DATABASE_URL", "INSTANCE_ID", "INSTANCE_NAME", "FIELD_ENCRYPTION_KEY", "BLIND_INDEX_KEY", "JWT_SECRET", "ENVIRONMENT",
          "FIELD_ENCRYPTION_KEY_FILE", "FIELD_ENCRYPTION_KEY_COMMAND", "BLIND_INDEX_KEY_FILE", "BLIND_INDEX_KEY_COMMAND",
          "JWT_SECRET_FILE", "JWT_SECRET_COMMAND", "RECORDINGS_DIR"}


def load(slug: str) -> tuple[dict, dict]:
    d = instances_dir() / slug
    if not (d / "instance.json").exists():
        raise SystemExit(f"no such instance: {slug}")
    meta = json.loads((d / "instance.json").read_text(encoding="utf-8"))
    env = {}
    for line in (d / ".env").read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#") and "=" in line:
            k, _, v = line.partition("=")
            env[k] = v
    return meta, env


def child_env(env: dict) -> dict:
    return {**{k: v for k, v in os.environ.items() if k not in _STRIP}, **env}


def slugs(one: str | None) -> list[str]:
    return [one] if one else sorted(p.parent.name for p in instances_dir().glob("*/instance.json"))


_VERIFY = ("from app.db import engine, SessionLocal; from app import instance; "
           "instance.verify(engine, SessionLocal); print('ok')")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["list", "upgrade", "verify", "run"])
    ap.add_argument("slug", nargs="?")
    a = ap.parse_args(argv)
    if a.cmd == "list":
        for s in slugs(None):
            m, _ = load(s)
            print(f"{s:20} {m['instance_id']:26} api:{m['api_port']} ui:{m['ui_port']}  db:{m['database']}  {m['environment']}")
        return 0
    if a.cmd == "run":
        if not a.slug:
            raise SystemExit("run needs a slug")
        m, env = load(a.slug)
        return subprocess.call([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(m["api_port"])],
                               cwd=ROOT / "backend", env=child_env(env))
    rc = 0
    for s in slugs(a.slug):
        m, env = load(s)
        if a.cmd == "upgrade":
            cmd, cwd = [sys.executable, "-m", "alembic", "upgrade", "head"], ROOT
        else:
            cmd, cwd = [sys.executable, "-c", _VERIFY], ROOT / "backend"
        r = subprocess.run(cmd, cwd=cwd, env=child_env(env), capture_output=True, text=True)
        tail = (r.stdout + r.stderr).strip().splitlines()[-1:] or [""]
        print(f"{s:20} {a.cmd}: {'OK' if r.returncode == 0 else 'FAILED'}  {tail[0] if r.returncode else ''}")
        rc |= r.returncode
    return rc


if __name__ == "__main__":
    sys.exit(main())
