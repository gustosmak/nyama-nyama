import sqlalchemy as sa
from database.schema_v1 import dishes

metadata = sa.MetaData()
users = sa.Table(
    "users",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("email", sa.String(120), unique=True, nullable=False),
    sa.Column("password_hash", sa.String(255), nullable=False),
    sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
    sa.Column("created_at", sa.DateTime, server_default=sa.func.now(), nullable=False),
    sa.Column("last_login", sa.DateTime),
)
tokens = sa.Table(
    "user_sessions",
    metadata,
    sa.Column("digest", sa.String(64), primary_key=True),
    sa.Column("user_id", sa.ForeignKey(users.c.id), nullable=False),
    sa.Column("expires_at", sa.BigInteger, nullable=False),
)
orders = sa.Table(
    "orders",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("user_id", sa.ForeignKey(users.c.id), nullable=False, index=True),
    sa.Column("dish_id", sa.ForeignKey(dishes.c.id), nullable=False),
    sa.Column("price_kop", sa.Integer, nullable=False),
    sa.Column("rating", sa.Integer),
    sa.Column("created_at", sa.DateTime, server_default=sa.func.now(), nullable=False),
)
