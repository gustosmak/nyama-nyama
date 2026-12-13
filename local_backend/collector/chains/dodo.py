"""Разовый сбор меню «Додо Пицца» (официальный сайт, публичный API меню).

Сайт dodopizza.ru за антиботом (Qrator): обычный HTTP-клиент получает челлендж.
Меню отдаёт открытый API, но его запросы идут из браузера, поэтому снимаем
ответ прямо из DevTools-сети headed Chrome (CDP):

  GET https://dodopizza.ru/api/v5/menu/delivery/countries/643/localities/0000002b-...?...

Ответ: {items:[...], structure:[{title, items:[ref]}]}, где ref = {"$id":"#/items/N"}.
У пиццы цена лежит в variations[].product.price (рубли); у комбо/прочего — item.price.
Для карточки пиццы берём цену базового размера (минимальную среди вариаций).
"""
import json
import re
import subprocess
import sys
import time

import httpx
import websocket

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PORT = 9341
PROFILE = r"C:\Users\PC\StudioProjects\_chrome_prof_dodo"
PAGE = "https://dodopizza.ru/moscow"
MENU_RE = "/api/v5/menu/"
OUT = r"C:\Users\PC\StudioProjects\nyama-nyama\local_backend\collector\snapshots_dodo.json"

KIND_BY_SECTION = {
    "Пиццы": "main",
    "Римские пиццы": "main",
    "Комбо": "main",
    "Закуски": "side",
    "Обеды": "main",
    "Кофе и чай": "drink",
    "Напитки": "drink",
    "Завтраки": "main",
    "Десерты": "dessert",
    "Любят дети": "main",
    "Соусы": "other",
}
DROP_SECTIONS = {"Мерч"}
JUNK = ("раскраска", "колпак", "мерч", "игрушк", "брелок", "патч", "наклейк")


def capture_menu() -> dict:
    proc = subprocess.Popen([
        CHROME, f"--remote-debugging-port={PORT}", f"--user-data-dir={PROFILE}",
        "--no-first-run", "--no-default-browser-check", "--window-size=1280,900", "about:blank",
    ])
    try:
        base = f"http://127.0.0.1:{PORT}"
        for _ in range(60):
            try:
                httpx.get(base + "/json/version", timeout=1)
                break
            except Exception:
                time.sleep(0.5)
        page = next(t for t in httpx.get(base + "/json").json() if t["type"] == "page")
        ws = websocket.create_connection(page["webSocketDebuggerUrl"], timeout=180)
        cid = {"n": 0}

        def call(method, params=None):
            cid["n"] += 1
            ws.send(json.dumps({"id": cid["n"], "method": method, "params": params or {}}))
            while True:
                msg = json.loads(ws.recv())
                if msg.get("id") == cid["n"]:
                    return msg

        call("Network.enable")
        call("Page.enable")
        call("Page.navigate", {"url": PAGE})

        menu_rid = None
        deadline = time.time() + 45
        ws.settimeout(1)
        while time.time() < deadline:
            try:
                msg = json.loads(ws.recv())
            except websocket.WebSocketTimeoutException:
                continue
            if msg.get("method") == "Network.responseReceived":
                p = msg["params"]
                url = (p.get("response") or {}).get("url") or ""
                if MENU_RE in url and (p.get("response") or {}).get("status") == 200:
                    menu_rid = p["requestId"]
                    break
        if not menu_rid:
            raise RuntimeError("menu response not captured")
        body = ""
        for _ in range(10):
            try:
                res = call("Network.getResponseBody", {"requestId": menu_rid})
                body = (res.get("result") or {}).get("body") or ""
            except Exception:
                body = ""
            if body:
                break
            time.sleep(0.5)
        call("Browser.close")
        return json.loads(body)
    finally:
        try:
            proc.terminate()
        except Exception:
            pass


def ref_index(obj) -> int | None:
    if isinstance(obj, dict) and "$ref" in obj:
        m = re.search(r"#/items/(\d+)", obj["$ref"])
        if m:
            return int(m.group(1))
    return None


def price_of(item: dict) -> int | None:
    try:
        return int(round(float(item["price"]) * 100))
    except (TypeError, ValueError, KeyError):
        return None


def min_variation_price(item: dict, items: list) -> int | None:
    best = None
    for var in item.get("variations") or []:
        prod = var.get("product") or {}
        if not isinstance(prod, dict):
            idx = ref_index(var)
            prod = items[idx] if idx is not None else {}
        price = price_of(prod)
        if price and (best is None or price < best):
            best = price
    return best


def main() -> int:
    data = capture_menu()
    items = data.get("items") or []
    structure = data.get("structure") or []
    if not items or not structure:
        print("empty menu", flush=True)
        return 1

    dishes, seen = [], set()
    for section in structure:
        title = str(section.get("title") or "Меню").strip()[:60] or "Меню"
        if title in DROP_SECTIONS:
            continue
        kind = KIND_BY_SECTION.get(title, "main")
        before = len(dishes)
        for pos in section.get("items") or []:
            idx = ref_index(pos.get("menuItem") or pos)
            if idx is None or idx >= len(items):
                continue
            item = items[idx]
            name = str(item.get("name") or "").strip()
            if not name or name in seen:
                continue
            if any(w in name.lower() for w in JUNK):
                continue
            price = price_of(item) or min_variation_price(item, items)
            if not price:
                continue
            seen.add(name)
            dishes.append({"name": name, "section": title, "kind": kind, "price_kop": price})
        print(f"  {title}: +{len(dishes) - before} (всего {len(dishes)})", flush=True)

    snapshot = {
        "restaurant": {"name": "Додо Пицца", "address": "Москва, сеть ресторанов", "lat": 55.7558, "lon": 37.6173},
        "source": "official",
        "source_url": "https://dodopizza.ru/moscow",
        "fetched_at": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat(),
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
