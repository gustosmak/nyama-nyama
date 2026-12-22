import asyncio
import os
import time
import httpx
import sqlalchemy as sa
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.dialects.postgresql import insert as pg_insert
from database.schema_v1 import location_cache
from agents.matching import distance_m


QUERIES = ("ресторан", "кафе", "фастфуд", "пицца", "суши", "кофейня", "бар", "шаурма")
SEARCH_TIMEOUT = httpx.Timeout(3.0, connect=2.0)


async def search(client, query, latitude, longitude, radius_m, limit, key):
    """None — запрос к 2ГИС не удался, [] — рубрика пустая."""
    try:
        response = await client.get(
            "https://catalog.api.2gis.com/3.0/items",
            params={
                "q": query,
                "type": "branch",
                "point": f"{longitude},{latitude}",
                "radius": radius_m,
                "page_size": limit,
                "sort": "distance",
                "fields": "items.point,items.address_name,items.rubrics",
                "key": key,
            },
            timeout=SEARCH_TIMEOUT,
        )
        data = response.json()
    except Exception:
        return None
    code = data.get("meta", {}).get("code")
    if code == 404:
        return []
    if code != 200:
        return None
    return (data.get("result") or {}).get("items") or []


async def find_restaurants(client, latitude, longitude, radius_m=2000, limit=10):
    key = os.getenv("TWO_GIS_API_KEY")
    if not key:
        raise RuntimeError("location_key")
    # Все рубрики спрашиваем одной волной: последовательные батчи складывали
    # задержки 2ГИС и выбивали узел за его бюджет.
    pages = await asyncio.gather(
        *(
            search(client, query, latitude, longitude, radius_m, limit, key)
            for query in QUERIES
        )
    )
    if any(page is None for page in pages):
        retried = await asyncio.gather(
            *(
                search(client, query, latitude, longitude, radius_m, limit, key)
                if page is None
                else asyncio.sleep(0, result=page)
                for query, page in zip(QUERIES, pages)
            )
        )
        pages = retried
    failed = sum(page is None for page in pages)
    result = []
    seen = set()
    for row in (row for page in pages if page for row in page):
        gis_id = str(row.get("id") or "")
        point = row.get("point") or {}
        if (
            not gis_id
            or not row.get("name")
            or point.get("lat") is None
            or point.get("lon") is None
        ):
            continue
        dist = round(distance_m(latitude, longitude, point["lat"], point["lon"]))
        if dist > radius_m or gis_id in seen:
            continue
        seen.add(gis_id)
        result.append(
            dict(
                gis_id=gis_id,
                name=row["name"],
                address=row.get("address_name", ""),
                lat=point["lat"],
                lon=point["lon"],
                cuisine=", ".join(
                    r["name"] for r in row.get("rubrics", []) if r.get("name")
                ),
                distance_m=dist,
            )
        )
    if not result and failed == len(QUERIES):
        raise RuntimeError("location_failed")
    result.sort(key=lambda row: row["distance_m"])
    return result


def cached(engine, key):
    with engine.connect() as conn:
        return conn.scalar(
            sa.select(location_cache.c.payload).where(
                location_cache.c.key == key, location_cache.c.expires_at > time.time()
            )
        )


def cache(engine, key, rows):
    now = int(time.time())
    with engine.begin() as conn:
        conn.execute(location_cache.delete().where(location_cache.c.expires_at <= now))
        insert = sqlite_insert if conn.dialect.name == "sqlite" else pg_insert
        data = dict(payload=rows, expires_at=now + 300)
        conn.execute(
            insert(location_cache)
            .values(key=key, **data)
            .on_conflict_do_update(index_elements=["key"], set_=data)
        )
