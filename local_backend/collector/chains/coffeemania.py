"""Разовый сбор меню «Кофемания» (официальный сайт, Next.js).

Страница https://coffeemania.ru/menu отдаёт всё меню в __NEXT_DATA__:
props.pageProps.categories[].products[] {title, price (копейки), weight, variants}.
Варианты (variants) — это опции «какая основа» с ценой 0, их пропускаем.
"""
import json
import re
import sys
from datetime import datetime, timezone

import httpx

URL = "https://coffeemania.ru/menu"
OUT = r"C:\Users\PC\StudioProjects\nyama-nyama\local_backend\collector\snapshots_coffeemania.json"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/158.0 Safari/537.36",
    "Accept-Language": "ru-RU,ru;q=0.9",
}
DRINK = ("кофе", "чай", "напит", "смузи", "коктейл", "какао", "матча")


def kind_of(section: str) -> str:
    low = section.lower()
    if any(w in low for w in DRINK):
        return "drink"
    return "main"


def main() -> int:
    r = httpx.get(URL, headers=HEADERS, timeout=60, follow_redirects=True)
    r.raise_for_status()
    m = re.search(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', r.text, re.S)
    if not m:
        print("no __NEXT_DATA__", file=sys.stderr)
        return 1
    props = json.loads(m.group(1))["props"]["pageProps"]
    dishes = []
    SKIP_SECTIONS = {"Весовой чай и кофе в зёрнах", "Начинки и соусы"}
    for cat in props.get("categories") or []:
        section = (cat.get("title") or "").strip()
        if not section or section in SKIP_SECTIONS:
            continue
        for prod in cat.get("products") or []:
            title = (prod.get("title") or "").strip()
            price = prod.get("price")
            if not title or not isinstance(price, int) or price <= 0:
                continue
            desc = prod.get("weight")
            dishes.append({
                "name": title,
                "section": section[:60],
                "kind": kind_of(section),
                "price_kop": price,
                "description": desc,
            })
    # в меню есть пары «одно название в разделе, разные цены» (объёмы/порции):
    # разводим их ценой, иначе ingestion отвергает конфликтующие дубли
    seen = set()
    final = []
    for d in dishes:
        name = d["name"]
        key = (name, d["section"])
        if key in seen:
            name = f"{name} ({d['price_kop'] // 100} ₽)"
            key = (name, d["section"])
            n = 2
            while key in seen:
                name = f"{name} #{n}"
                key = (name, d["section"])
                n += 1
        seen.add(key)
        final.append({**d, "name": name})
    dishes = final
    snapshot = {
        "restaurant": {"name": "Кофемания", "address": "Москва, сеть кофеен", "lat": 55.7558, "lon": 37.6173},
        "source": "official",
        "source_url": URL,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "ttl_hours": 8760,
        "is_verified": True,
        "dishes": dishes,
    }
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(snapshot, f, ensure_ascii=False, indent=1)
    print(f"Кофемания: {len(dishes)} dishes, {len({d['section'] for d in dishes})} sections -> {OUT}")
    return 0 if len(dishes) >= 20 else 1


if __name__ == "__main__":
    sys.exit(main())
