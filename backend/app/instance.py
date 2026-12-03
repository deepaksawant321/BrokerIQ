"""Dedicated-instance identity.

Each customer firm gets its own deployment: own database, own encryption/blind-index/JWT keys, own recordings store.
The risk this module removes is a *wiring* mistake - pointing instance A's app (or worker, or script) at instance B's
database. Provisioning stamps the database with the instance id plus a key check value; at start-up the app must
present the same id AND be able to decrypt the check value with its keys, otherwise it refuses to run.

If INSTANCE_ID is unset (legacy single-firm deployment) nothing is enforced; non-dev logs a warning.
"""
import logging

from sqlalchemy import inspect

from . import crypto
from . import models as m
from .config import get_settings

log = logging.getLogger("brokeriq")
_CTX = "InstanceInfo.key_check"


class InstanceMismatch(RuntimeError):
    pass


def _check_value(instance_id: str) -> str:
    return f"brokeriq-instance:{instance_id}"


def stamp(db, instance_id: str, name: str) -> None:
    """Called once by provisioning. Refuses to overwrite a stamp for a different instance."""
    row = db.query(m.InstanceInfo).first()
    if row:
        if row.instance_id != instance_id:
            raise InstanceMismatch(f"database already belongs to instance '{row.instance_id}'")
        return
    db.add(m.InstanceInfo(instance_id=instance_id, name=name,
                          key_check=crypto.encrypt_str(_check_value(instance_id), _CTX)))
    db.commit()


def verify(engine, session_factory) -> None:
    s = get_settings()
    if not s.instance_id:
        if s.environment != "dev":
            log.warning("INSTANCE_ID is not set: this deployment is not tied to a dedicated instance")
        return
    if "InstanceInfo" not in inspect(engine).get_table_names():
        raise InstanceMismatch("Database has no instance stamp (run `alembic upgrade head`, then provisioning).")
    with session_factory() as db:
        row = db.query(m.InstanceInfo).first()
        if row is None:
            raise InstanceMismatch(f"Database is not stamped for instance '{s.instance_id}'. Run scripts/provision_instance.py.")
        if row.instance_id != s.instance_id:
            raise InstanceMismatch(f"This app is configured as instance '{s.instance_id}' but the database belongs to "
                                   f"'{row.instance_id}'. Check DATABASE_URL.")
        try:
            ok = crypto.decrypt_str(row.key_check, _CTX) == _check_value(s.instance_id)
        except crypto.DecryptionError:
            ok = False
        if not ok:
            raise InstanceMismatch("The configured encryption key does not match this database (wrong instance's key?).")


def info() -> dict:
    s = get_settings()
    return {"instance_id": s.instance_id or None, "instance_name": s.instance_name or None}
