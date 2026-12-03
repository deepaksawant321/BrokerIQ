"""Initialise a NEW, empty dedicated instance (run by scripts/provision_instance.py inside the instance's own environment).

Creates roles, the default call-compliance rules as UNAPPROVED (the customer's Compliance Officer approves them - the
same governance as any rule change), stamps the database with the instance identity and creates the first Super Admin.
No synthetic/demo data is loaded. The admin password comes from BOOTSTRAP_ADMIN_PASSWORD (never argv).
Refuses to run on a database that already has users.
"""
import argparse
import os
import sys

from . import instance, models as m
from .config import ROOT, get_settings
from .core import ALL_ROLES, SUPER_ADMIN
from .db import SessionLocal, engine
from .security import hash_password

sys.path.insert(0, str(ROOT / "ai-services"))
from call_monitoring.pipeline import DEFAULT_RULES  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--admin-email", required=True)
    ap.add_argument("--admin-name", default="Instance Administrator")
    a = ap.parse_args(argv)
    s = get_settings()
    pw = os.environ.get("BOOTSTRAP_ADMIN_PASSWORD", "")
    if not s.instance_id or len(pw) < 12:
        print("INSTANCE_ID and a BOOTSTRAP_ADMIN_PASSWORD of 12+ characters are required", file=sys.stderr)
        return 2
    with SessionLocal() as db:
        if db.query(m.User).count():
            print("Database already has users; refusing to bootstrap.", file=sys.stderr)
            return 1
        instance.stamp(db, s.instance_id, s.instance_name or s.instance_id)
        roles = {n: m.Role(name=n, description=f"{n} role") for n in ALL_ROLES}
        db.add_all(roles.values())
        db.flush()
        db.add(m.User(email=a.admin_email, full_name=a.admin_name, password_hash=hash_password(pw),
                      role_id=roles[SUPER_ADMIN].id))
        for r in DEFAULT_RULES:
            db.add(m.ComplianceRule(**r, is_approved=False))
        db.commit()
    print(f"instance '{s.instance_id}' initialised")
    return 0


if __name__ == "__main__":
    sys.exit(main())
