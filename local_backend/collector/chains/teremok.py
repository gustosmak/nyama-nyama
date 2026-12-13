"""Разовый сбор меню «Теремок» (официальный сайт, публичный API).

teremok.ru — не антибот, API открыт обычным запросом:
  GET https://teremok.ru/api/main/menu/tree/                     — дерево категорий
  GET https://teremok.ru/api/main/menu/category/?id=<cat>&city_id=17 — позиции категории
  GET https://teremok.ru/api/main/offerbuffer/list/?menu_id=<id>&city_id=17 — цены позиции
Цен в дереве/категориях нет: каждая позиция отдаёт список офферов по ресторанам Москвы
(цена может отличаться на десятки рублей), поэтому берём медианную цену по городу.
"""
import json
import statistics
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import httpx

BASE = "https://teremok.ru/api/main"
CITY = 17  # Москва
OUT = r"C:\Users\PC\StudioProjects\nyama-nyama\local_backend\collector\snapshots_teremok.json"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/158.0 Safari/537.36",
    "Accept": "application/json",
}

KIND_HINTS = (
    ("drink", ("напит", "кофе", "чай", "морс", "компот", "квас", "сок", "лимонад")),
    ("dessert", ("десерт", "сладк", "выпечк", "торт", "пирож", "морожен")),
    ("other", ("соус", "добавк", "приправ", "пакет", "прибор")),
    ("side", ("гарнир",)),
)
JUNK = ("пакет", "прибор", "салфетк", "крышк")


def kind_of(name: str, section: str) -> str:
    low = f"{name} {section}".lower()
    for kind, words in KIND_HINTS:
        if any(w in low for w in words):
            return kind
    return "main"


def main() -> int:
    with httpx.Client(headers=HEADERS, timeout=40, follow_redirects=True) as client:
        tree = client.get(BASE + "/menu/tree/").json()
        children = {}
        for c in tree:
            children.setdefault(c["parent_id"], []).append(c["id"])
        leaves = [c["id"] for c in tree if not children.get(c["id"])]

        def load_category(cid: int):
            items = client.get(BASE + "/menu/category/", params={"id": cid, "city_id": CITY}).json().get("items") or []
            return cid, items

        with ThreadPoolExecutor(max_workers=8) as pool:
            cat_items = dict(pool.map(load_category, leaves))

        items, seen = {}, set()
        for cid in leaves:
            name = next(c["name"] for c in tree if c["id"] == cid)
            for it in cat_items.get(cid) or []:
                if it["id"] in seen:
                    continue
                seen.add(it["id"])
                items[it["id"]] = {"title": it["title"], "code": it.get("code"), "section": name}

        def load_prices(mid: int):
            data = client.get(BASE + "/offerbuffer/list/", params={"menu_id": mid, "city_id": CITY}).json()
            prices = [int(o["price"]) for o in data.get("items") or [] if o.get("price")]
            return mid, (int(statistics.median(prices)) if prices else None)

        ids = list(items)
        with ThreadPoolExecutor(max_workers=8) as pool:
            prices = dict(pool.map(load_prices, ids))

    dishes = []
    seen_names = set()
    for mid, meta in items.items():
        title = str(meta["title"]).strip()
        price = prices.get(mid)
        key = (title.casefold(), meta[section].casefold())
        if not title or not price or key in seen_names:
            continue
        if any(w in title.lower() for w in JUNK):
            continue
        seen_names.add(key)
        dishes.append({
            "name": title,
            "section": meta["section"][:60],
            "kind": kind_of(title, meta["section"]),
            "price_kop": price * 100,
        })

    by_section = {}
    for d in dishes:
        by_section.setdefault(d["section"], {})
        by_section[d["section"]][d["kind"]] = by_section[d["section"]].get(d["kind"], 0) + 1
    section_kind = {s: max(k, key=k.get) for s, k in by_section.items()}
    for d in dishes:
        d["kind"] = section_kind[d["section"]]

    snapshot = {
        "restaurant": {"name": "Теремок", "address": "Москва, сеть ресторанов", "lat": 55.7558, "lon": 37.6173},
        "source": "official",
        "source_url": "https://teremok.ru/menu/",
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "ttl_hours": 8760,
        "is_verified": True,
        "dishes": dishes,
    }
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(snapshot, f, ensure_ascii=False, indent=1)
    print(f"categories: {len(leaves)}, items: {len(items)}, dishes: {len(dishes)} -> {OUT}", flush=True)
    return 0 if len(dishes) >= 10 else 1


if __name__ == "__main__":
    sys.exit(main())
