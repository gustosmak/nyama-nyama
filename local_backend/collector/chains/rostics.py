"""Разовый сбор меню Rostic's с официального сайта (один снимок, без обновлений).

Схема: sitemap.xml -> /product/<id> -> JSON-LD Product -> snapshot для ingestion.
"""
import json
import re
import sys
import time
from datetime import datetime, timezone

import httpx

BASE = "https://rostics.ru"
SITEMAP = BASE + "/sitemap.xml"
OUT = r"C:\Users\PC\StudioProjects\nyama-nyama\local_backend\collector\snapshots_rostics.json"
LD_RE = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.S)


def product_urls(client: httpx.Client) -> list[str]:
    xml = client.get(SITEMAP, timeout=30).text
    locs = re.findall(r"<loc>([^<]+)</loc>", xml)
    urls = []
    for u in locs:
        if "/product/" in u:
            urls.append(u)
        elif u.endswith(".xml"):
            try:
                sub = client.get(u, timeout=30).text
                urls += [x for x in re.findall(r"<loc>([^<]+)</loc>", sub) if "/product/" in x]
            except httpx.HTTPError:
                pass
    return sorted(set(urls))


def parse_product(html: str) -> dict | None:
    for m in LD_RE.finditer(html):
        try:
            data = json.loads(m.group(1))
        except json.JSONDecodeError:
            continue
        nodes = data if isinstance(data, list) else [data]
        for node in nodes:
            if isinstance(node, dict) and node.get("@type") == "Product":
                offers = node.get("offers") or {}
                if isinstance(offers, list):
                    offers = offers[0] if offers else {}
                price = offers.get("price")
                if not price:
                    continue
                try:
                    price_kop = int(round(float(price) * 100))
                except (TypeError, ValueError):
                    continue
                if price_kop <= 0:
                    continue
                return {
                    "name": (node.get("name") or "").strip(),
                    "description": (node.get("description") or "").strip() or None,
                    "price_kop": price_kop,
                    "image_url": (node.get("image") or [None])[0],
                    "sku": str(node.get("sku") or ""),
                }
    return None


def main() -> int:
    with httpx.Client(headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
                      follow_redirects=True) as client:
        urls = product_urls(client)
        print(f"product pages: {len(urls)}", flush=True)
        dishes, seen = [], set()
        for i, url in enumerate(urls, 1):
            try:
                r = client.get(url, timeout=30)
                if r.status_code != 200:
                    print(f"  skip {r.status_code} {url}", flush=True)
                    continue
                item = parse_product(r.text)
            except httpx.HTTPError as exc:
                print(f"  err {type(exc).__name__} {url}", flush=True)
                continue
            if not item or not item["name"]:
                continue
            key = item["name"].lower()
            if key in seen:
                continue
            seen.add(key)
            dishes.append({
                "name": item["name"],
                "section": "Меню",
                "kind": "main",
                "price_kop": item["price_kop"],
                "description": item["description"],
                "image_url": item["image_url"],
            })
            if i % 25 == 0:
                print(f"  processed {i}/{len(urls)} (kept {len(dishes)})", flush=True)
            time.sleep(0.12)

    snapshot = [{
        "restaurant": {
            "name": "Rostic's",
            "address": "Москва, сеть ресторанов",
            "lat": 55.7558,
            "lon": 37.6173,
        },
        "source": "official",
        "source_url": BASE,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "ttl_hours": 8760,
        "is_verified": True,
        "dishes": dishes,
    }]
    json.dump(snapshot, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"dishes: {len(dishes)} -> {OUT}", flush=True)
    return 0 if dishes else 1


if __name__ == "__main__":
    sys.exit(main())
