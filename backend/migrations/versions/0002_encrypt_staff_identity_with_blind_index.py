"""encrypt staff identity with a blind index

Users.email / Users.full_name become encrypted columns (VARCHAR(max) on SQL Server). Login needs lookup by email, so a
keyed HMAC "blind index" (Users.email_bidx, unique) is added and the old unique constraint on the now-unsearchable
email column is dropped. Existing rows keep their plaintext until you run `python scripts/encrypt_data.py migrate`
(the app reads both forms in the meantime); the index is backfilled here from whatever form the email is in.

Needs BLIND_INDEX_KEY (non-dev) - see docs/DEPLOYMENT_GUIDE.md. Downgrade is deliberately unsupported.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-03
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mssql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

_TEXT = sa.Text().with_variant(mssql.VARCHAR("max"), "mssql")
_UQ = {"uq": "uq_%(table_name)s_%(column_0_name)s"}  # lets SQLite batch mode address its unnamed UNIQUE(email)


def _email_unique_name(bind) -> str:
    if bind.dialect.name == "sqlite":
        return "uq_Users_email"
    if bind.dialect.name == "mssql":  # SQLAlchemy cannot reflect SQL Server unique constraints reliably; ask the catalog
        name = bind.execute(sa.text(
            "SELECT kc.name FROM sys.key_constraints kc "
            "JOIN sys.index_columns ic ON ic.object_id = kc.parent_object_id AND ic.index_id = kc.unique_index_id "
            "JOIN sys.columns c ON c.object_id = ic.object_id AND c.column_id = ic.column_id "
            "WHERE kc.parent_object_id = OBJECT_ID('Users') AND kc.type = 'UQ' AND c.name = 'email'")).scalar()
        if not name:
            raise RuntimeError("could not find the unique constraint on Users.email")
        return name
    for u in sa.inspect(bind).get_unique_constraints("Users"):
        if u["column_names"] == ["email"]:
            return u["name"]
    raise RuntimeError("could not find the unique constraint on Users.email")


def upgrade() -> None:
    bind = op.get_bind()
    with op.batch_alter_table("Users") as b:
        b.add_column(sa.Column("email_bidx", sa.String(length=64), nullable=True))

    # Backfill the index. App code is imported here only because the HMAC key and algorithm live there.
    from app import crypto
    rows = bind.execute(sa.text("SELECT id, email FROM Users")).fetchall()
    for uid, email in rows:
        plain = crypto.decrypt_str(email, "user.email") if crypto.is_encrypted(email) else email
        bind.execute(sa.text("UPDATE Users SET email_bidx = :b WHERE id = :i"), {"b": crypto.blind_index(plain), "i": uid})

    uq_name = _email_unique_name(bind)
    with op.batch_alter_table("Users", naming_convention=_UQ) as b:
        b.drop_constraint(uq_name, type_="unique")  # must go before the column becomes VARCHAR(max) (not indexable)
        b.alter_column("email", existing_type=sa.String(length=255), type_=_TEXT, existing_nullable=False)
        b.alter_column("full_name", existing_type=sa.String(length=150), type_=_TEXT, existing_nullable=False)
        b.alter_column("email_bidx", existing_type=sa.String(length=64), nullable=False)
        b.create_unique_constraint("uq_Users_email_bidx", ["email_bidx"])


def downgrade() -> None:
    raise RuntimeError("Refusing to downgrade: it would have to decrypt every staff email. Restore from backup instead.")
