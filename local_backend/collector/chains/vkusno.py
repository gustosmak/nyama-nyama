"""Разовый сбор меню «Вкусно — и точка» (официальный сайт, публичный API).

Сайт отдаёт полное меню города обычным JSON:
  GET https://vkusnoitochka.ru/api/menu/city/{cityId}
где cityId Москвы — 5dfc9fd451f0dc92455bee95 (из /api/restaurants/cities).
Ответ: {categories:[{id,name,slug,products:[id...]}...], products:{id:{name,price,...}}}.
Цены уже в рублях («78.0»). Nuxt payload больше не нужен.
"""
import json
import sys
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

import httpx

API = "https://vkusnoitochka.ru/api/menu/city/{city_id}"
MOSCOW = "5dfc9fd451f0dc92455bee95"
OUT = r"C:\Users\PC\StudioProjects\nyama-nyama\local_backend\collector\snapshots_vkusno.json"


def kind_of(name: str, section: str) -> str:
    low = f"{name} {section}".lower()
    if any(w in low for w in ("напит", "кофе", "чай", "капучино", "латте", "кола", "сок", "морс", "вода", "лимонад", "милкшейк", "американо", "капучино")):
        return "drink"
    if any(w in low for w in ("соус", "приправ", "добавк", "кетчуп", "пакет", "салфетк", "палочк")):
        return "other"
    if any(w in low for w in ("десерт", "пирож", "торт", "чизкейк", "морожен", "донат", "маффин", "печень", "круассан")):
        return "dessert"
    if any(w in low for w in ("картоф", "наггетс", "стрипс", "палоч", "дольк", "фри", "снек", "салат")):
        return "side"
    return "main"


def main() -> int:
    UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/158.0 Safari/537.36"}
    with httpx.Client(headers=UA, follow_redirects=True, timeout=40) as client:
        data = client.get(API.format(city_id=MOSCOW)).json()

    cats = data.get("categories") or []
    products = data.get("products") or {}
    dishes, seen = [], set()
    for cat in cats:
        section = str(cat.get("name") or "Меню").strip()[:60] or "Меню"
        ids = list(cat.get("products") or [])
        for sub in cat.get("subcategories") or []:
            ids.extend(sub.get("products") or [])
        before = len(dishes)
        for pid in ids:
            p = products.get(str(pid))
            if not isinstance(p, dict):
                continue
            name = str(p.get("name") or "").strip()
            if not name or name in seen:
                continue
            try:
                price = Decimal(str(p.get("price")))
            except (InvalidOperation, ValueError):
                continue
            if price <= 0:
                continue
            seen.add(name)
            dishes.append({
                "name": name,
                "section": section,
                "kind": kind_of(name, section),
                "price_kop": int((price * 100).to_integral_value()),
            })
        print(f"  {section}: +{len(dishes) - before} (всего {len(dishes)})", flush=True)

    # ingestion требует единый kind внутри секции — выравниваем по большинству
    by_section = {}
    for d in dishes:
        by_section.setdefault(d["section"], {})
        by_section[d["section"]][d["kind"]] = by_section[d["section"]].get(d["kind"], 0) + 1
    section_kind = {s: max(k, key=k.get) for s, k in by_section.items()}
    for d in dishes:
        d["kind"] = section_kind[d["section"]]

    snapshot = {
        "restaurant": {"name": "Вкусно — и точка", "address": "Москва, сеть ресторанов", "lat": 55.7558, "lon": 37.6173},
        "source": "official",
        "source_url": "https://vkusnoitochka.ru/menu",
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "ttl_hours": 8760,
        "is_verified": True,
        "dishes": dishes,
    }
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(snapshot, f, ensure_ascii=False, indent=1)
    print(f"dishes: {len(dishes)} -> {OUT}", flush=True)
    return 0 if len(dishes) >= 10 else 1


if __name__ == "__main__":
    sys.exit(main())
