"""Разовый сбор меню «Бургер Кинг» (официальный сайт, публичный API заказа).

Сайт burgerkingrus.ru (Nuxt 3) защищён Qrator/ServicePipe: обычный httpx получает
JS-челлендж. Но меню отдаёт открытый API заказа, который работает без challenge:
  POST https://orderapp.burgerkingrus.ru/gateway/menu-composition/api/v7/menu
  body: {"params":{"restaurant_id":null,"type":"stay","source":"web","keys":null}}
Ответ: {result:{categories:[{name,menu_positions:[{id,type}]}...],
        dishes:[...], combos:[...], groups:[...]}}
Цены в копейках (11999 = 119,99 ₽).
"""
import json
import sys
from datetime import datetime, timezone

import httpx

API = "https://orderapp.burgerkingrus.ru/gateway/menu-composition/api/v7/menu"
OUT = r"C:\Users\PC\StudioProjects\nyama-nyama\local_backend\collector\snapshots_burgerking.json"

KIND_BY_SECTION = {
    "напитки": "drink",
    "соусы": "other",
    "десерты": "dessert",
    "картофель и закуски": "side",
}


def kind_of(name: str, section: str) -> str:
    low = f"{name} {section}".lower()
    if any(w in low for w in ("напит", "кола", "сок", "вода", "кофе", "чай", "лимонад", "милкшейк", "морс")):
        return "drink"
    if any(w in low for w in ("соус", "кетчуп", "приправ", "добавк", "пакет")):
        return "other"
    if any(w in low for w in ("десерт", "морожен", "пирог", "торт", "донат", "маффин", "печень", "чизкейк", "макфлурри")):
        return "dessert"
    if any(w in low for w in ("картоф", "фри", "наггетс", "стрипс", "луковые", "снек", "салат")):
        return "side"
    return "main"


def main() -> int:
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/158.0 Safari/537.36",
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Origin": "https://burgerkingrus.ru",
        "Referer": "https://burgerkingrus.ru/",
    }
    body = {"params": {"restaurant_id": None, "type": "stay", "source": "web", "keys": None}}
    with httpx.Client(headers=headers, follow_redirects=True, timeout=40) as client:
        resp = client.post(API, content=json.dumps(body))
        resp.raise_for_status()
        data = resp.json()

    res = data.get("result") or {}
    by_id = {}
    for key in ("dishes", "combos", "groups"):
        for obj in res.get(key) or []:
            info = obj.get("main_info") or {}
            if info.get("id") is not None:
                by_id[(info.get("type") or key[:-1], info["id"])] = obj

    dishes, seen = [], set()
    for cat in res.get("categories") or []:
        section = str(cat.get("name") or "Меню").strip()[:60] or "Меню"
        positions = list(cat.get("menu_positions") or [])
        for sub in cat.get("subcategories") or []:
            positions.extend(sub.get("menu_positions") or [])
        before = len(dishes)
        for pos in positions:
            typ = pos.get("type")
            if typ not in ("dish", "combo", "group"):
                continue
            obj = by_id.get((typ, pos.get("id")))
            if not obj:
                continue
            info = obj.get("main_info") or {}
            name = str(info.get("name") or "").strip()
            if not name or name in seen:
                continue
            if any(w in name.lower() for w in ("салфетк", "сумка", "пакет", "прибор", "приправ")):
                continue
            price = (obj.get("coronas") or {}).get("coronas_price") or info.get("price")
            try:
                price_kop = int(price)
            except (TypeError, ValueError):
                continue
            if price_kop <= 0:
                continue
            seen.add(name)
            dishes.append({
                "name": name,
                "section": section,
                "kind": KIND_BY_SECTION.get(section.lower(), kind_of(name, section)),
                "price_kop": price_kop,
            })
        print(f"  {section}: +{len(dishes) - before} (всего {len(dishes)})", flush=True)

    by_section = {}
    for d in dishes:
        by_section.setdefault(d["section"], {})
        by_section[d["section"]][d["kind"]] = by_section[d["section"]].get(d["kind"], 0) + 1
    section_kind = {s: max(k, key=k.get) for s, k in by_section.items()}
    for d in dishes:
        d["kind"] = section_kind[d["section"]]

    snapshot = {
        "restaurant": {"name": "Бургер Кинг", "address": "Москва, сеть ресторанов", "lat": 55.7558, "lon": 37.6173},
        "source": "official",
        "source_url": "https://burgerkingrus.ru/menu",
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
