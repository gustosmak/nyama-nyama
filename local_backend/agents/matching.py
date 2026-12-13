import math
import re
from difflib import SequenceMatcher
from unidecode import unidecode
import sqlalchemy as sa
from database.schema_v1 import restaurants


def normalized(value):
    text = re.sub(r"\b(ооо|ип|кафе|ресторан)\b", " ", str(value or "").casefold())
    return " ".join(re.findall(r"[a-z0-9]+", unidecode(text.replace("&", " ")).lower()))


def address_key(value):
    text = re.sub(
        r"\b(москва|улица|ул|город|г|дом|д)\b", " ", str(value or "").casefold()
    )
    text = re.sub(r"\b(корпус|корп|к)\.?\s*", "к", text)
    return normalized(text).replace(" ", "").replace("kb", "kv")


def distance_m(a, b, c, d):
    x, y = math.radians(c - a), math.radians(d - b)
    h = (
        math.sin(x / 2) ** 2
        + math.cos(math.radians(a)) * math.cos(math.radians(c)) * math.sin(y / 2) ** 2
    )
    return 12742000 * math.asin(math.sqrt(min(1, h)))


def base_name(value):
    """Сеть по названию до первой запятой: «Тануки, сеть японских...» -> tanuki."""
    return normalized(str(value or "").split(",")[0])


def match_places(engine, places):
    matched = {}
    with engine.begin() as conn:
        all_rows = conn.execute(
            sa.select(restaurants).where(restaurants.c.is_active)
        ).mappings().all()
        for place in places:
            name = normalized(place["name"])
            lat, lon = place["lat"], place["lon"]
            start = sa.select(restaurants).where(restaurants.c.is_active)
            exact = []
            if place.get("gis_id"):
                exact.append(restaurants.c.gis_id == place["gis_id"])
            if place.get("osm_id") and place.get("osm_type"):
                exact.append(
                    sa.and_(
                        restaurants.c.osm_id == place["osm_id"],
                        restaurants.c.osm_type == place["osm_type"],
                    )
                )
            delta = 0.0023 / max(0.01, abs(math.cos(math.radians(lat))))
            nearby = sa.and_(
                restaurants.c.lat.between(lat - 0.0023, lat + 0.0023),
                restaurants.c.lon.between(lon - delta, lon + delta),
            )
            rows = conn.execute(
                start.where(
                    sa.or_(*exact, restaurants.c.normalized_name == name, nearby)
                )
            ).mappings()
            scores = []
            for row in rows:
                same_id = bool(place.get("gis_id") and place["gis_id"] == row["gis_id"])
                same_osm = bool(
                    place.get("osm_id")
                    and place.get("osm_type")
                    and (place["osm_id"], place["osm_type"])
                    == (row["osm_id"], row["osm_type"])
                )
                if not same_id and row["gis_id"] and place.get("gis_id"):
                    continue
                addr = address_key(place.get("address"))
                same_addr = bool(addr and addr == address_key(row["address"]))
                dist = (
                    math.inf
                    if row["lat"] is None or row["lon"] is None
                    else distance_m(lat, lon, row["lat"], row["lon"])
                )
                similarity = SequenceMatcher(None, name, row["normalized_name"]).ratio()
                if same_id or same_osm:
                    score = 4
                elif (
                    name
                    and name == row["normalized_name"]
                    and (same_addr or dist <= 250)
                ):
                    score = 3 if same_addr else 2
                elif similarity >= 0.88 and dist <= 250:
                    score = 1
                else:
                    continue
                scores.append((score, row["id"]))
            if not scores:
                # Сеть: меню одинаковое во всех точках, поэтому подхватываем
                # ближайшую точку сети из каталога по названию до запятой.
                base = base_name(place["name"])
                chain, best = None, math.inf
                for row in all_rows:
                    if not base or base_name(row["name"]) != base or row["id"] in matched:
                        continue
                    dist = (
                        math.inf
                        if row["lat"] is None or row["lon"] is None
                        else distance_m(lat, lon, row["lat"], row["lon"])
                    )
                    if dist < best:
                        best, chain = dist, row["id"]
                if chain is not None:
                    matched.setdefault(chain, place)
                    continue
            if scores:
                best = max(s[0] for s in scores)
                ids = [rid for score, rid in scores if score == best]
                if len(ids) == 1:
                    rid = ids[0]
                    matched.setdefault(rid, place)
                    if place.get("gis_id"):
                        conn.execute(
                            restaurants.update()
                            .where(
                                restaurants.c.id == rid, restaurants.c.gis_id.is_(None)
                            )
                            .values(gis_id=place["gis_id"])
                        )
                    if place.get("osm_id") and place.get("osm_type"):
                        conn.execute(
                            restaurants.update()
                            .where(
                                restaurants.c.id == rid, restaurants.c.osm_id.is_(None)
                            )
                            .values(osm_id=place["osm_id"], osm_type=place["osm_type"])
                        )
    return matched
