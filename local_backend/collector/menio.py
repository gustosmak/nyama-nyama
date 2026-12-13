"""Turn Menio / Cenaly guest-API menus into ingestion snapshots.

The platform has two public contours, both with an open, guest-level LLM API:

* ``cenaly.ru`` (Russian brand, RUB)   -> ``https://api.cenaly.ru/llm/v1``
* ``meni.ge``   (Georgian brand, GEL)  -> ``https://api.meni.ge/llm/v1``
  (``api.menio.ru`` is not a working host: the gateway answers 404 / bad cert)

A venue is addressed by its location code — the uppercase segment of its menu
URL (``https://cenaly.ru/DEMO`` -> ``DEMO``; ``https://okixedngbufd.meni.ge/ru``
-> ``OKIXEDNGBUFD``). The API needs no auth:

    GET {base}/locations/{code}/store-info
    GET {base}/locations/{code}/menu?lang=ru

Prices come back in ``location.currency``. The catalog stores kopecks, so only
RUB venues are ingested by default; other currencies are refused unless
``--force-currency`` is passed (no currency conversion is performed).

Usage:
    python -m collector.menio --code DEMO --dry
    python -m collector.menio --code MYCAFE --ttl 8760 --ingest
    python -m collector.menio --url https://mycafe.menio.ru/ru --ingest

Caveat: there is no public directory of venues, so the code has to come from a
menu URL / QR code.  Even the platform's own ``DEMO`` / ``TEST`` locations
exist but have empty menus.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
CONTOURS = (
    ("https://api.cenaly.ru/llm/v1", "https://cenaly.ru/{code}"),
    ("https://api.meni.ge/llm/v1", "https://meni.ge/{code}"),
)
CODE_RE = re.compile(r"([a-z0-9]{6,16})\.(?:menio\.ru|meni\.ge)")
DRINK_WORDS = ("напит", "бар", "коктейл", "вино", "пиво", "кофе", "чай", "сок", "вода")


class LocationNotFound(Exception):
    pass


def session() -> httpx.Client:
    return httpx.Client(
        timeout=30,
        headers={"User-Agent": "nyama-collector/0.1", "Accept": "application/json"},
    )


def resolve_code(raw: str) -> str:
    """Accept a bare code, a venue URL, or a full API URL."""
    value = raw.strip()
    match = CODE_RE.search(value.lower())
    if match:
        return match.group(1).upper()
    bare = value.rstrip("/").rsplit("/", 1)[-1].split("?")[0]
    return bare.upper()


def get_json(client: httpx.Client, url: str) -> dict:
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            r = client.get(url)
            if r.status_code == 404:
                raise LocationNotFound(url)
            r.raise_for_status()
            return r.json()
        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            last_error = exc
            time.sleep(1 + attempt)
    raise SystemExit(f"Menio API: {last_error}")


def fetch_venue(client: httpx.Client, code: str) -> tuple[dict, dict, str, str]:
    """Return (store-info, menu, page_url, currency) from the first contour
    where the code exists."""
    for base, page_template in CONTOURS:
        try:
            store = get_json(client, f"{base}/locations/{code}/store-info")
            menu = get_json(client, f"{base}/locations/{code}/menu?lang=ru")
        except LocationNotFound:
            continue
        currency = (
            (menu.get("location") or {}).get("currency")
            or (store.get("payment") or {}).get("currency")
            or ""
        )
        return store, menu, page_template.format(code=code.lower()), currency
    raise SystemExit(f"Menio: location {code} не найдена ни в cenaly.ru, ни в meni.ge")


def price_kop(price) -> int | None:
    if price in (None, ""):
        return None
    try:
        return int((Decimal(str(price)) * 100).to_integral_value())
    except (InvalidOperation, ValueError):
        return None


def dishes(menu: dict) -> list[dict]:
    out: dict[tuple[str, str], dict] = {}
    sections = [c for c in (menu.get("categories") or []) if c.get("name")]
    uncategorized = menu.get("uncategorized") or []
    if uncategorized:
        sections.append({"name": "Меню", "items": uncategorized})
    for section in sections:
        name = (section.get("name") or "Меню").strip()
        kind = "drink" if any(w in name.lower() for w in DRINK_WORDS) else "main"
        for item in section.get("items") or []:
            title = (item.get("name") or "").strip()
            kop = price_kop(item.get("price"))
            if not title or not kop or kop <= 0:
                continue
            out[(name, title)] = {
                "name": title,
                "section": name,
                "kind": kind,
                "price_kop": kop,
            }
    return list(out.values())


def make_snapshot(store: dict, menu: dict, page_url: str, ttl: int) -> dict:
    location = store.get("location") or {}
    return {
        "restaurant": {
            "name": (store.get("name") or "").strip(),
            "address": (store.get("address") or "").strip(),
            "lat": location.get("lat"),
            "lon": location.get("lng"),
        },
        "source": "menio",
        "source_url": page_url,
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "ttl_hours": ttl,
        "is_verified": True,
        "dishes": dishes(menu),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--code", help="location code, e.g. DEMO")
    target.add_argument("--url", help="venue URL, e.g. https://okixedngbufd.meni.ge/ru")
    parser.add_argument("--out", default="snapshots_menio.json")
    parser.add_argument("--ttl", type=int, default=8760)
    parser.add_argument("--ingest", action="store_true")
    parser.add_argument("--force-currency", action="store_true")
    parser.add_argument("--dry", action="store_true", help="print stats, write/ingest nothing")
    args = parser.parse_args()

    code = resolve_code(args.code or args.url)
    client = session()
    store, menu, page_url, currency = fetch_venue(client, code)
    client.close()
    snapshot = make_snapshot(store, menu, page_url, args.ttl)
    print(
        f"{snapshot['restaurant']['name'] or code}: currency={currency or '?'} "
        f"dishes={len(snapshot['dishes'])} address={snapshot['restaurant']['address']!r} "
        f"page={page_url}"
    )

    if args.dry:
        return
    if not snapshot["dishes"]:
        raise SystemExit("Menio: у заведения нет позиций с ценами")
    if currency != "RUB" and not args.force_currency:
        raise SystemExit(
            f"Menio: валюта {currency}, а каталог хранит копейки. "
            "Нужен рублёвый филиал или --force-currency (пересчёта валют нет)."
        )
    if currency != "RUB":
        print(f"WARNING: {currency} prices written as if rubles (--force-currency)")

    out = Path(args.out)
    out.write_text(json.dumps([snapshot], ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"snapshot -> {out}")
    if args.ingest:
        result = subprocess.run(
            [sys.executable, "-m", "ingestion", "--file", str(out.resolve())], cwd=ROOT
        )
        if result.returncode:
            raise SystemExit("ingestion failed")


if __name__ == "__main__":
    main()
