from pathlib import Path
import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect

ROOT = Path(__file__).resolve().parents[1]


def _cfg(engine):
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "backend" / "migrations"))
    cfg.attributes["engine"] = engine
    return cfg


def _diff(engine):
    from app.db import Base
    with engine.connect() as c:
        return compare_metadata(MigrationContext.configure(c, opts={"compare_type": True}), Base.metadata)


def test_upgrade_head_builds_exactly_the_models_schema(tmp_path):
    eng = create_engine(f"sqlite:///{(tmp_path / 'm.db').as_posix()}")
    command.upgrade(_cfg(eng), "head")
    from app.db import Base
    names = set(inspect(eng).get_table_names())
    assert set(Base.metadata.tables) <= names and "alembic_version" in names
    assert _diff(eng) == []                                     # models and migrations agree: nothing to autogenerate


def test_there_is_a_single_head_and_it_is_the_frozen_baseline_or_later():
    sd = ScriptDirectory(str(ROOT / "backend" / "migrations"))
    assert len(sd.get_heads()) == 1                             # parallel branches would be a merge conflict in schema


def test_stamp_path_for_databases_created_by_create_all(tmp_path):
    from app.db import Base
    eng = create_engine(f"sqlite:///{(tmp_path / 's.db').as_posix()}")
    Base.metadata.create_all(eng)
    cfg = _cfg(eng)
    command.stamp(cfg, "head")
    command.upgrade(cfg, "head")                                # no-op, must not try to recreate tables
    assert _diff(eng) == []


def test_baseline_refuses_to_downgrade(tmp_path):
    eng = create_engine(f"sqlite:///{(tmp_path / 'd.db').as_posix()}")
    cfg = _cfg(eng)
    command.upgrade(cfg, "head")
    with pytest.raises(RuntimeError, match="Downgrade is not supported"):   # newest revision refuses first
        command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    eng2 = create_engine(f"sqlite:///{(tmp_path / 'e.db').as_posix()}")
    cfg2 = _cfg(eng2)
    command.upgrade(cfg2, "0001")
    with pytest.raises(RuntimeError, match="Refusing to downgrade"):
        command.downgrade(cfg2, "base")
    assert "Customers" in inspect(eng).get_table_names()        # nothing was dropped


def test_non_dev_refuses_to_start_without_migration_history(tmp_path):
    import subprocess, sys, os
    env = {**os.environ, "ENVIRONMENT": "prod", "JWT_SECRET": "x" * 40, "FIELD_ENCRYPTION_KEY": "",
           "DATABASE_URL": f"sqlite:///{(tmp_path / 'p.db').as_posix()}"}
    from cryptography.fernet import Fernet
    env["FIELD_ENCRYPTION_KEY"] = Fernet.generate_key().decode()
    out = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0,'backend'); import app.main"], cwd=ROOT, env=env,
                         capture_output=True, text=True)
    assert out.returncode != 0 and "alembic upgrade head" in out.stderr
