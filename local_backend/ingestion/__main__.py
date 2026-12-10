import argparse
import json
import time
from datetime import datetime, timezone
from pathlib import Path
import sqlalchemy as sa
from database.schema_v1 import restaurants
from database.store import open_engine, migrate
from ingestion.providers import fetch, parse
from ingestion.catalog import save_snapshot


def main():
    parser = argparse.ArgumentParser(description="Import a verified full menu snapshot")
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--file", type=Path)
    src.add_argument("--url")
    parser.add_argument(
        "--approved-host", help="Official feed host for which terms permit this job"
    )
    parser.add_argument("--html-metadata", type=Path)
    parser.add_argument(
        "--restaurant-id",
        type=int,
        help="Known restaurant for refresh and failure status",
    )
    args = parser.parse_args()
    engine = open_engine()
    migrate(engine)
    if args.url and args.restaurant_id:
        with engine.connect() as conn:
            expiry = conn.scalar(
                sa.select(restaurants.c.expires_at).where(
                    restaurants.c.id == args.restaurant_id,
                    ~restaurants.c.menu_unknown,
                    restaurants.c.source_url == args.url,
                )
            )
            if expiry and expiry > time.time():
                print("Cached until", expiry)
                return
    try:
        raw = (
            args.file.read_bytes() if args.file else fetch(args.url, args.approved_host)
        )
        metadata = (
            json.loads(args.html_metadata.read_text(encoding="utf8"))
            if args.html_metadata
            else None
        )
        if args.url and metadata is not None:
            metadata.update(
                source="official",
                source_url=args.url,
                fetched_at=datetime.now(timezone.utc).isoformat(),
            )
        snapshot = parse(raw, metadata)
        if args.restaurant_id:
            with engine.connect() as conn:
                row = (
                    conn.execute(
                        sa.select(restaurants).where(
                            restaurants.c.id == args.restaurant_id
                        )
                    )
                    .mappings()
                    .one()
                )
                if (row["name"], row["address"]) != (
                    snapshot.restaurant.name,
                    snapshot.restaurant.address,
                ):
                    raise ValueError("Restaurant identity mismatch")
        print("Imported restaurant", save_snapshot(engine, snapshot, raw))
    except Exception:
        if args.restaurant_id:
            with engine.begin() as conn:
                conn.execute(
                    restaurants.update()
                    .where(
                        restaurants.c.id == args.restaurant_id,
                        restaurants.c.expires_at <= int(time.time()),
                    )
                    .values(menu_unknown=True)
                )
        raise


if __name__ == "__main__":
    main()
