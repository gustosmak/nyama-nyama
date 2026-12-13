"""Turn 2GIS catalogue menus into ingestion snapshots (local demo tool).

Reads the same public endpoints the 2gis-parser project uses, but talks to
them directly: the search API (v2) and the market product API (v5, needs
locale=ru). Output is a list of Snapshot dicts accepted by ingestion.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
KEY = "rutnpt3272"
SEARCH = "https://catalog.api.2gis.ru/2.0/catalog/branch/search"
MENUS = "https://market-backend.api.2gis.ru/5.0/product/items_by_branch"
FIELDS = "items.rubrics,items.address,items.point,items.name,items.id"
REGION_MOSCOW = 32
DRINK_WORDS = ("напит", "бар", "коктейл", "вино", "пиво", "кофе", "чай")
EVENT_CATEGORIES = {"Мероприятия", "Акции", "Новости"}
# «Личный кабинет» 2ГИС: прайс-лист заведения и позиции, заведённые вручную.
# «Pointer» — меню, подключённое к 2ГИС через интеграцию (цены в рублях).
OWNER_SOURCES = {"LkPriceList", "LkPriceItemManual", "Pointer"}
# «Parsing» — снимок, который 2ГИС сам спарсил с сайта заведения: цены есть,
# но актуальность никто не гарантирует, включаем только флагом.
PARSED_SOURCE = "Parsing"
STORE_RUBRICS = {"Продукты", "Магазины", "Аптеки", "Супермаркеты", "Алкогольные магазины"}
MAX_PRICE_KOP = 5_000_000  # 50 000 ₽: отрезает банкетные прайсы и опт
MAX_VENUE_ITEMS = 1500  # больше — это не меню, а каталог маркетплейса (Яндекс Лавка и т. п.)


def session() -> httpx.Client:
    return httpx.Client(timeout=30, headers={"User-Agent": "nyama-collector/0.1"})


def search_venues(client: httpx.Client, query: str, limit: int) -> list[dict]:
    venues: list[dict] = []
    seen: set[str] = set()
    page = 1
    while len(venues) < limit and page <= 100:
        r = client.get(
            SEARCH,
            params={
                "q": query,
                "region_id": REGION_MOSCOW,
                "page": page,
                "page_size": 10,
                "key": KEY,
                "fields": FIELDS,
            },
        )
        r.raise_for_status()
        items = (r.json().get("result") or {}).get("items") or []
        if not items:
            break
        for item in items:
            if item["id"] in seen:
                continue
            seen.add(item["id"])
            venues.append(item)
        page += 1
        time.sleep(0.2)
    return venues[:limit]


def fetch_menu(client: httpx.Client, branch_id: str, max_items: int = 1600) -> list[dict]:
    items: list[dict] = []
    page = 1
    while True:
        r = client.get(
            MENUS,
            params={"branch_id": branch_id, "page": page, "page_size": 50, "locale": "ru"},
        )
        if r.status_code != 200:
            return items
        result = r.json().get("result") or {}
        batch = result.get("items") or []
        items.extend(batch)
        if not batch or len(items) >= (result.get("total") or 0) or len(items) > max_items:
            break
        page += 1
        time.sleep(0.2)
    return items


def dishes(raw: list[dict], sources: set[str] = OWNER_SOURCES) -> list[dict]:
    out: dict[tuple[str, str], dict] = {}
    for entry in raw:
        product = entry.get("product") or {}
        offer = entry.get("offer") or {}
        price = offer.get("price")
        if not price or price <= 0:
            continue
        if (product.get("source") or {}).get("code") not in sources:
            continue
        name = (product.get("name") or "").strip()
        if not name:
            continue
        categories = [c.get("label") for c in (product.get("categories") or [])]
        if set(categories) & EVENT_CATEGORIES:
            continue
        kop = int(round(price * 100))
        if kop > MAX_PRICE_KOP:
            continue
        section = categories[0] if categories else "Меню"
        kind = "drink" if any(w in section.lower() for w in DRINK_WORDS) else "main"
        image = (product.get("images") or [None])[0]
        if image:
            image = image.split("?")[0]
        out[(section, name)] = {
            "name": name,
            "section": section,
            "kind": kind,
            "price_kop": int(round(price * 100)),
            "description": product.get("description") or None,
            "image_url": image,
        }
    return list(out.values())


def make_snapshot(venue: dict, menu: list[dict]) -> dict:
    branch_id = str(venue["id"]).split("_")[0]
    point = venue.get("point") or {}
    return {
        "restaurant": {
            "name": venue.get("name") or "",
            "address": venue.get("address_name") or "",
            "lat": point.get("lat"),
            "lon": point.get("lon"),
            "gis_id": branch_id,
        },
        "source": "2gis",
        "source_url": f"https://2gis.ru/moscow/firm/{branch_id}",
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "ttl_hours": 8760,
        "is_verified": True,
        "dishes": menu,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--query", default="кафе")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--out", default="snapshots_2gis.json")
    parser.add_argument("--ingest", action="store_true")
    parser.add_argument(
        "--include-parsed",
        action="store_true",
        help="добавить меню, спарсенные 2ГИС с сайтов (актуальность не гарантирована)",
    )
    args = parser.parse_args()

    sources = set(OWNER_SOURCES)
    if args.include_parsed:
        sources.add(PARSED_SOURCE)

    client = session()
    venues = search_venues(client, args.query, args.limit)
    snapshots: list[dict] = []
    skipped = 0
    for venue in venues:
        rubrics = {r.get("name") for r in (venue.get("rubrics") or [])}
        if rubrics & STORE_RUBRICS:
            skipped += 1
            continue
        branch_id = str(venue["id"]).split("_")[0]
        raw = fetch_menu(client, branch_id)
        if len(raw) > MAX_VENUE_ITEMS:
            skipped += 1
            print(f"  skip {venue.get('name')}: каталог из {len(raw)} позиций")
            continue
        menu = dishes(raw, sources=sources)
        if not menu or not venue.get("address_name"):
            skipped += 1
            continue
        snapshots.append(make_snapshot(venue, menu))
        print(f"  ok {venue.get('name')}: {len(menu)} dishes")

    out = Path(args.out)
    out.write_text(json.dumps(snapshots, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"venues={len(venues)} snapshots={len(snapshots)} skipped={skipped} -> {out}")

    if args.ingest:
        for snap in snapshots:
            tmp = (out.parent / f"_one_{snap['restaurant']['gis_id']}.json").resolve()
            tmp.write_text(json.dumps(snap, ensure_ascii=False), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, "-m", "ingestion", "--file", str(tmp)],
                cwd=ROOT,
            )
            tmp.unlink(missing_ok=True)
            if result.returncode:
                print("ingestion failed:", snap["restaurant"]["name"])
    client.close()


if __name__ == "__main__":
    main()
