"""One-shot bulk harvest: several 2GIS queries -> snapshots -> ingest.

Keeps only substantial menus (>= --min-dishes) so the demo DB has real,
non-toy menus. Local tool, not part of the backend.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from collector import twogis

DEFAULT_QUERIES = [
    "ресторан",
    "кафе",
    "пицца",
    "суши",
    "бургер",
    "кофейня",
    "бар",
    "пекарня",
    "шаурма",
    "стейк",
    "паста",
    "вегетарианский ресторан",
]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--queries", default=",".join(DEFAULT_QUERIES))
    parser.add_argument("--limit", type=int, default=20, help="venues per query")
    parser.add_argument("--min-dishes", type=int, default=15)
    parser.add_argument("--max-total", type=int, default=400)
    parser.add_argument("--out", default="snapshots_big.json")
    parser.add_argument("--ingest", action="store_true")
    args = parser.parse_args()

    client = twogis.session()
    seen: set[str] = set()
    snapshots: list[dict] = []
    report: list[tuple[str, int]] = []
    skipped = 0

    for query in args.queries.split(","):
        query = query.strip()
        if not query:
            continue
        try:
            venues = twogis.search_venues(client, query, args.limit)
        except Exception as exc:  # network hiccup: keep going
            print(f"[{query}] search failed: {exc}")
            continue
        for venue in venues:
            if len(snapshots) >= args.max_total:
                break
            gis = str(venue.get("id", "")).split("_")[0]
            if not gis or gis in seen:
                continue
            seen.add(gis)
            rubrics = {r.get("name") for r in (venue.get("rubrics") or [])}
            if rubrics & twogis.STORE_RUBRICS:
                skipped += 1
                continue
            try:
                raw = twogis.fetch_menu(client, gis)
            except Exception:
                skipped += 1
                continue
            if len(raw) > twogis.MAX_VENUE_ITEMS:
                skipped += 1
                continue
            menu = twogis.dishes(raw)
            if not menu or not venue.get("address_name") or len(menu) < args.min_dishes:
                skipped += 1
                continue
            snapshots.append(twogis.make_snapshot(venue, menu))
            report.append((venue.get("name", "?"), len(menu)))
            print(f"  ok {venue.get('name')}: {len(menu)} dishes [{query}]")
        print(f"[{query}] total snapshots: {len(snapshots)}")

    out = Path(args.out)
    out.write_text(json.dumps(snapshots, ensure_ascii=False, indent=1), encoding="utf-8")
    report.sort(key=lambda item: -item[1])
    print("\n=== biggest menus ===")
    for name, count in report[:15]:
        print(f"  {count:5d}  {name}")
    print(f"\nsnapshots={len(snapshots)} skipped={skipped} -> {out}")

    if args.ingest:
        ok = 0
        failed = 0
        for snapshot in snapshots:
            gis = snapshot["restaurant"]["gis_id"]
            tmp = (out.parent / f"_one_{gis}.json").resolve()
            tmp.write_text(json.dumps(snapshot, ensure_ascii=False), encoding="utf-8")
            try:
                result = subprocess.run(
                    [sys.executable, "-m", "ingestion", "--file", str(tmp)],
                    cwd=twogis.ROOT,
                    capture_output=True,
                    text=True,
                )
                ok += 1 if result.returncode == 0 else 0
                failed += 0 if result.returncode == 0 else 1
            finally:
                tmp.unlink(missing_ok=True)
        print(f"ingested ok={ok} failed={failed}")

    client.close()


if __name__ == "__main__":
    main()
