"""Keep unverified legacy rows isolated from the live menu."""

from alembic import op
import sqlalchemy as sa
from database.schema_v1 import metadata

revision = "0001_catalog"
down_revision = None


def upgrade():
    conn = op.get_bind()
    existing = set(sa.inspect(conn).get_table_names())
    old = [
        t
        for t in ("orders", "dishes", "sections", "branches", "restaurants")
        if t in existing
    ]
    for table in old:
        if "legacy_" + table in existing:
            raise RuntimeError("Archive already exists: legacy_" + table)
    if old and conn.dialect.name == "postgresql":
        conn.exec_driver_sql("CREATE SCHEMA IF NOT EXISTS legacy_catalog")
        for table in old:
            conn.exec_driver_sql(f'ALTER TABLE "{table}" SET SCHEMA legacy_catalog')
    else:
        for table in old:
            op.rename_table(table, "legacy_" + table)
    metadata.create_all(conn)


def downgrade():
    raise RuntimeError(
        "Restore a pre-migration backup to recover the previous catalog."
    )
