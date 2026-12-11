from alembic import op
from database.accounts_v2 import metadata

revision = "0002_accounts"
down_revision = "0001_catalog"


def upgrade():
    metadata.create_all(op.get_bind())


def downgrade():
    raise RuntimeError("Restore a database backup to downgrade.")
