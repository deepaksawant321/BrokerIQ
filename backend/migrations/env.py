"""Alembic environment: uses the application's own engine and models (single source of truth for DATABASE_URL)."""
from alembic import context
from sqlalchemy.dialects import mssql

from app import models  # noqa: F401  (registers every table on Base.metadata)
from app.db import Base, engine

target_metadata = Base.metadata
_engine = context.config.attributes.get("engine") or engine  # tests/tools may inject another engine


def render_item(type_, obj, autogen_context):
    """Migrations must not import app code at run time (it changes; a migration must not). Encrypted columns are plain
    text columns as far as the database is concerned, so freeze them as such."""
    if type_ == "type" and obj.__class__.__name__ in ("EncryptedText", "EncryptedJSON"):
        autogen_context.imports.add("from sqlalchemy.dialects import mssql")
        return "sa.Text().with_variant(mssql.VARCHAR('max'), 'mssql')"
    return False


def _opts(**extra):
    return dict(target_metadata=target_metadata, compare_type=True, render_item=render_item,
                render_as_batch=_engine.dialect.name == "sqlite",  # SQLite cannot ALTER most things in place
                **extra)


def run_migrations_offline() -> None:
    context.configure(url=str(_engine.url), literal_binds=True, dialect_opts={"paramstyle": "named"}, **_opts())
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    with _engine.connect() as conn:
        sqlite = conn.dialect.name == "sqlite"
        if sqlite:
            # Batch mode rebuilds tables (copy -> DROP -> rename). With FK enforcement on, DROP TABLE of a table that other
            # rows reference fails. SQLite ignores this PRAGMA inside a transaction, so it must come first.
            conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
            conn.commit()  # end SQLAlchemy's autobegun transaction so Alembic owns (and commits) the migration transaction
        context.configure(connection=conn, **_opts())
        with context.begin_transaction():
            context.run_migrations()
        if sqlite:
            bad = conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
            conn.exec_driver_sql("PRAGMA foreign_keys=ON")
            conn.commit()
            if bad:
                raise RuntimeError(f"migration left {len(bad)} foreign-key violation(s)")


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
