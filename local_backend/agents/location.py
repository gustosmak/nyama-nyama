import os
import time
import sqlalchemy as sa
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.dialects.postgresql import insert as pg_insert
from database.schema_v1 import location_cache
from agents.matching import distance_m


QUERIES = ("ресторан", "кафе", "фастфуд", "пицца", "суши", "кофейня", "бар", "шаурма")


async def find_restaurants(client, latitude, longitude, radius_m=2000, limit=10):
    key = os.getenv("TWO_GIS_API_KEY")
    if not key:
        raise RuntimeError("location_key")
    fields = "items.point,items.address_name,items.rubrics"
    result = []
    seen = set()
    for query in QUERIES:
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
                    "fields": fields,
                    "key": key,
                },
            )
            data = response.json()
        except Exception:
            continue
        code = data.get("meta", {}).get("code")
        if code == 404:
            continue
        if code != 200:
            continue
        for row in (data.get("result") or {}).get("items") or []:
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
