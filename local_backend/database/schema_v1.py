"""Frozen catalog schema for Alembic revision 0001 (SQLite and PostgreSQL)."""

import sqlalchemy as sa

metadata = sa.MetaData()


def pk():
    return sa.Column("id", sa.Integer, primary_key=True)


def ref(name, target):
    return sa.Column(name, sa.ForeignKey(target), nullable=False, index=True)


def flag(name, default):
    return sa.Column(
        name,
        sa.Boolean,
        nullable=False,
        server_default=sa.true() if default else sa.false(),
    )


def provenance():
    return [
        sa.Column("source", sa.String, nullable=False),
        sa.Column("source_url", sa.String, nullable=False),
        sa.Column("fetched_at", sa.BigInteger, nullable=False),
        sa.Column("expires_at", sa.BigInteger, nullable=False),
        sa.Column("updated_at", sa.BigInteger, nullable=False),
    ]


restaurants = sa.Table(
    "restaurants",
    metadata,
    pk(),
    sa.Column("name", sa.String, nullable=False),
    sa.Column("normalized_name", sa.String, nullable=False),
    sa.Column("address", sa.String, nullable=False),
    sa.Column("lat", sa.Float),
    sa.Column("lon", sa.Float),
    sa.Column("osm_id", sa.String),
    sa.Column("osm_type", sa.String),
    sa.Column("gis_id", sa.String, unique=True),
    sa.Column("cuisine", sa.String),
    sa.Column("phone", sa.String),
    sa.Column("website", sa.String),
    sa.Column("rating", sa.Float),
    flag("is_active", True),
    flag("menu_unknown", True),
    *provenance(),
    sa.UniqueConstraint("osm_type", "osm_id"),
    sa.UniqueConstraint("normalized_name", "address"),
)
sa.Index("ix_catalog_location", restaurants.c.lat, restaurants.c.lon)
sa.Index("ix_catalog_name", restaurants.c.normalized_name)
branches = sa.Table(
    "branches",
    metadata,
    pk(),
    ref("restaurant_id", "restaurants.id"),
    sa.Column("osm_id", sa.String),
    sa.Column("address", sa.String, nullable=False),
    sa.Column("lat", sa.Float),
    sa.Column("lon", sa.Float),
    flag("is_active", True),
    sa.UniqueConstraint("restaurant_id", "address"),
)
sections = sa.Table(
    "sections",
    metadata,
    pk(),
    ref("restaurant_id", "restaurants.id"),
    sa.Column("name", sa.String, nullable=False),
    sa.Column("sort_order", sa.Integer, server_default="0"),
    sa.Column("kind", sa.String, nullable=False),
    sa.CheckConstraint("kind in ('main','drink','side','dessert','other')"),
    sa.UniqueConstraint("restaurant_id", "name"),
    sa.UniqueConstraint("restaurant_id", "id"),
)
dishes = sa.Table(
    "dishes",
    metadata,
    pk(),
    ref("restaurant_id", "restaurants.id"),
    sa.Column("section_id", sa.Integer, nullable=False),
    sa.Column("name", sa.String, nullable=False),
    sa.Column("price_kop", sa.Integer, nullable=False),
    sa.Column("description", sa.Text),
    sa.Column("calories", sa.Integer),
    sa.Column("is_spicy", sa.Boolean),
    sa.Column("is_veg", sa.Boolean),
    sa.Column("image_url", sa.String),
    flag("is_available", True),
    flag("is_verified", False),
    *provenance(),
    sa.ForeignKeyConstraint(
        ["restaurant_id", "section_id"], ["sections.restaurant_id", "sections.id"]
    ),
    sa.UniqueConstraint("restaurant_id", "name", "section_id"),
    sa.CheckConstraint("price_kop > 0"),
    sa.CheckConstraint("calories IS NULL OR calories >= 0"),
)
location_cache = sa.Table(
    "location_cache",
    metadata,
    sa.Column("key", sa.String, primary_key=True),
    sa.Column("payload", sa.JSON, nullable=False),
    sa.Column("expires_at", sa.BigInteger, nullable=False),
)
imports = sa.Table(
    "menu_imports",
    metadata,
    pk(),
    ref("restaurant_id", "restaurants.id"),
    sa.Column("raw", sa.LargeBinary, nullable=False),
    *provenance(),
)
