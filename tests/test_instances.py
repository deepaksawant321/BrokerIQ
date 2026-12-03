"""Dedicated instances: provisioning is isolated, and mis-wiring one instance to another's database or keys is refused."""
import json
import subprocess
import sys

import pytest

from conftest import ROOT

sys.path.insert(0, str(ROOT / "scripts"))
import instances as fleet  # noqa: E402
import provision_instance as prov  # noqa: E402


@pytest.fixture(scope="module")
def two(tmp_path_factory, monkeypatch_module=None):
    base = tmp_path_factory.mktemp("instances")
    import os
    os.environ["BROKERIQ_INSTANCES_DIR"] = str(base)
    try:
        a = prov.provision("acme", "Acme Securities", "it@acme.example")
        b = prov.provision("birla", "Birla Broking", "it@birla.example")
        yield a, b
    finally:
        os.environ.pop("BROKERIQ_INSTANCES_DIR", None)


def run_in(env: dict, code: str):
    return subprocess.run([sys.executable, "-c", code], cwd=ROOT / "backend", env=fleet.child_env(env),
                          capture_output=True, text=True)


def test_each_instance_gets_its_own_identity_keys_database_and_ports(two):
    (ma, ea), (mb, eb) = fleet.load("acme"), fleet.load("birla")
    assert ma["instance_id"] != mb["instance_id"]
    assert (ma["api_port"], ma["ui_port"]) != (mb["api_port"], mb["ui_port"])
    for k in ("FIELD_ENCRYPTION_KEY", "BLIND_INDEX_KEY", "JWT_SECRET", "DATABASE_URL", "RECORDINGS_DIR"):
        assert ea[k] != eb[k], k
    assert ea["ENVIRONMENT"] == "prod" and ea["LLM_PROVIDER"] == "mock"  # safe defaults: nothing leaves the machine


def test_fresh_instance_has_admin_roles_unapproved_rules_and_no_demo_data(two):
    _, env = fleet.load("acme")
    out = run_in(env, "from app.db import SessionLocal; from app import models as m\n"
                      "db=SessionLocal(); print(json.dumps({'users':db.query(m.User).count(),'customers':db.query(m.Customer).count(),"
                      "'roles':db.query(m.Role).count(),'approved':db.query(m.ComplianceRule).filter_by(is_approved=True).count(),"
                      "'rules':db.query(m.ComplianceRule).count()}))".replace("print(", "import json;print(", 1))
    assert out.returncode == 0, out.stderr
    d = json.loads(out.stdout.strip().splitlines()[-1])
    assert d["users"] == 1 and d["customers"] == 0 and d["roles"] == 7
    assert d["rules"] > 0 and d["approved"] == 0  # the firm's Compliance Officer approves rules; we never pre-approve


def test_verify_passes_for_correctly_wired_instances(two):
    assert fleet.main(["verify"]) == 0


def test_first_admin_can_log_in_only_on_own_instance(two):
    pw = [l.split(": ", 1)[1] for l in (two[0] / "credentials.txt").read_text().splitlines() if l.startswith("password")][0]
    code = ("from fastapi.testclient import TestClient; from app.main import app\n"
            f"r=TestClient(app).post('/api/auth/login',json={{'email':'it@acme.example','password':'{pw}'}}); print(r.status_code)")
    assert run_in(fleet.load("acme")[1], code).stdout.strip().splitlines()[-1] == "200"
    assert run_in(fleet.load("birla")[1], code).stdout.strip().splitlines()[-1] == "401"


def test_app_refuses_another_instances_database(two):
    _, env_a = fleet.load("acme")
    _, env_b = fleet.load("birla")
    miswired = {**env_a, "DATABASE_URL": env_b["DATABASE_URL"]}
    r = run_in(miswired, "from app.main import app")
    assert r.returncode != 0 and "belongs to" in r.stderr


def test_app_refuses_database_with_another_instances_keys(two):
    _, env_a = fleet.load("acme")
    _, env_b = fleet.load("birla")
    wrong_key = {**env_a, "FIELD_ENCRYPTION_KEY": env_b["FIELD_ENCRYPTION_KEY"]}
    r = run_in(wrong_key, "from app.main import app")
    assert r.returncode != 0 and "does not match this database" in r.stderr


def test_unstamped_database_is_refused_when_instance_id_is_set(two, tmp_path):
    _, env_a = fleet.load("acme")
    empty = {**env_a, "DATABASE_URL": f"sqlite:///{(tmp_path / 'empty.db').as_posix()}"}
    assert subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, env=fleet.child_env(empty)).returncode == 0
    r = run_in(empty, "from app.main import app")
    assert r.returncode != 0 and "not stamped" in r.stderr


def test_provisioning_refuses_duplicates_and_bad_slugs(two):
    with pytest.raises(SystemExit):
        prov.provision("acme", "Again", "x@acme.example")
    with pytest.raises(SystemExit):
        prov.provision("Bad Slug!", "x", "x@x.example")


def test_bootstrap_refuses_a_database_that_already_has_users(two):
    _, env = fleet.load("acme")
    r = run_in({**env, "BOOTSTRAP_ADMIN_PASSWORD": "x" * 16}, "import sys; from app import bootstrap; sys.exit(bootstrap.main(['--admin-email','z@z.example']))")
    assert r.returncode == 1 and "already has users" in r.stderr
