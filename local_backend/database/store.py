import os
import time
from pathlib import Path
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from dotenv import load_dotenv
from database.schema_v1 import dishes, restaurants, sections

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")


def open_engine(url=None):
    url = url or os.environ.get("DATABASE_URL") or f"sqlite:///{ROOT / 'catalog.db'}"
    engine = sa.create_engine(url, pool_pre_ping=True)
    if engine.dialect.name == "sqlite":

        @sa.event.listens_for(engine, "connect")
        def configure(conn, _):
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA busy_timeout=1500")

    return engine


def migrate(engine):
    config = Config()
    config.set_main_option("script_location", str(ROOT / "migrations"))
    with engine.begin() as conn:
        if engine.dialect.name == "sqlite":
            conn.exec_driver_sql("BEGIN IMMEDIATE")
        elif engine.dialect.name == "postgresql":
            conn.exec_driver_sql("SELECT pg_advisory_xact_lock(492701337)")
        config.attributes["connection"] = conn
        command.upgrade(config, "head")


def get_menu_batch(engine, restaurant_ids=None):
    now = int(time.time())
    stmt = (
        sa.select(
            dishes,
            restaurants.c.name.label("restaurant_name"),
            sections.c.name.label("section"),
            sections.c.kind.label("section_kind"),
        )
        .select_from(
            dishes.join(restaurants, restaurants.c.id == dishes.c.restaurant_id).join(
                sections, sections.c.id == dishes.c.section_id
            )
        )
        .where(
            dishes.c.is_verified,
            dishes.c.is_available,
            dishes.c.expires_at > now,
            restaurants.c.is_active,
            ~restaurants.c.menu_unknown,
        )
        .order_by(dishes.c.restaurant_id, dishes.c.id)
    )
    if restaurant_ids is not None:
        stmt = stmt.where(dishes.c.restaurant_id.in_(restaurant_ids))
    result = {}
    with engine.connect() as conn:
        for row in conn.execute(stmt).mappings():
            dish = dict(row)
            dish["dish_id"] = dish["id"]
            cal = dish["calories"]
            dish["satiety"] = None if cal is None else min(100, cal // 10)
            group = result.setdefault(
                dish["restaurant_id"],
                {
                    "restaurant": {
                        "id": dish["restaurant_id"],
                        "name": dish["restaurant_name"],
                    },
                    "sections": {},
                    "dishes": [],
                },
            )
            group["sections"][dish["section_id"]] = {
                "id": dish["section_id"],
                "name": dish["section"],
                "kind": dish["section_kind"],
            }
            group["dishes"].append(dish)
    for group in result.values():
        group["sections"] = list(group["sections"].values())
    return result
