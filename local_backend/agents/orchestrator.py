import asyncio
import json
import logging
import os
import time
from collections import OrderedDict
from contextvars import ContextVar
from typing import TypedDict
import sqlalchemy as sa
from langgraph.graph import StateGraph, START, END
from agents import location, preference, ranking
from agents.matching import distance_m, match_places
from agents.set import build_sets, order_sets
from agents.validator import validated
from database.schema_v1 import imports, restaurants
from database.store import get_menu_batch


def db_nearby(engine, lat, lon, radius_m=2500):
    """Заведения из нашего каталога рядом с точкой — даже если 2ГИС их не вернул."""
    result = {}
    with engine.connect() as conn:
        rows = conn.execute(
            sa.select(restaurants).where(
                restaurants.c.is_active,
                restaurants.c.lat.is_not(None),
                restaurants.c.lon.is_not(None),
            )
        ).mappings()
        for row in rows:
            dist = distance_m(lat, lon, row["lat"], row["lon"])
            if dist <= radius_m:
                result[row["id"]] = dict(
                    gis_id=row["gis_id"],
                    name=row["name"],
                    address=row["address"] or "",
                    lat=row["lat"],
                    lon=row["lon"],
                    cuisine=row["cuisine"] or "",
                    distance_m=round(dist),
                )
    return result

log = logging.getLogger("nyama.pipeline")
trace = ContextVar("recommendation_timings")


class RecommendState(TypedDict, total=False):
    request: dict
    nearby: list
    profile: dict
    matches: dict
    menus: dict
    sets: dict
    ranked: dict
    valid: dict


async def timed(name, operation):
    start = time.perf_counter()
    try:
        return await operation
    finally:
        metrics = trace.get()
        metrics["ms"][name] = round((time.perf_counter() - start) * 1000, 2)
        metrics["calls"][name] = metrics["calls"].get(name, 0) + 1


class Cache:
    def __init__(self):
        self.entries = OrderedDict()

    def get(self, key):
        item = self.entries.get(key)
        if item and item[0] > time.time():
            self.entries.move_to_end(key)
            return item[1]
        self.entries.pop(key, None)
        return None

    def put(self, key, data, expires):
        self.entries[key] = expires, data
        self.entries.move_to_end(key)
        if len(self.entries) > 128:
            self.entries.popitem(last=False)


class Pipeline:
    def __init__(self, engine, client, find=None, model=None):
        self.engine = engine
        self.find = find or (
            lambda lat, lon: location.find_restaurants(client, lat, lon)
        )
        self.model = model or (
            lambda system, data: ranking.model_json(client, system, data)
        )
        self.use_model = model is not None or bool(os.getenv("CLOUD_RU_API_KEY"))
        self.profiles, self.menus = Cache(), Cache()
        graph = StateGraph(RecommendState)

        def node(name, fn, seconds, fallback):
            async def invoke(state):
                try:
                    return await timed(name, asyncio.wait_for(fn(state), seconds))
                except Exception as exc:
                    code = (
                        str(exc)
                        if str(exc) in ("location_key", "location_failed")
                        else name + "_failed"
                    )
                    trace.get()["warnings"].append(code)
                    log.warning("%s: %s", name, type(exc).__name__)
                    return fallback(state)

            graph.add_node(name, invoke)

        node("location", self.locate, 4.0, lambda s: {"nearby": []})
        node("preference", self.profile, 8.5, lambda s: {"profile": s["request"]})
        node("menu", self.menu, 1.25, lambda s: {"matches": {}, "menus": {}})
        node("set", self.sets, 2.2, lambda s: {"sets": {}})
        node(
            "ranking",
            self.rank,
            8.5,
            lambda s: {
                "ranked": {
                    b: sets[:15]
                    for b, sets in order_sets(
                        s["sets"], s["request"]["hunger"], s["profile"]
                    ).items()
                }
            },
        )
        node("validator", self.validate, 1.25, lambda s: {"valid": {}})
        graph.add_edge(START, "location")
        graph.add_edge(START, "preference")
        graph.add_edge(["location", "preference"], "menu")
        for a, b in (
            ("menu", "set"),
            ("set", "ranking"),
            ("ranking", "validator"),
            ("validator", END),
        ):
            graph.add_edge(a, b)
        self.graph = graph.compile()

    async def locate(self, state):
        req = state["request"]
        lat, lon = req["lat"], req["lon"]
        key = f"{lat:.5f},{lon:.5f}"
        rows = await asyncio.to_thread(location.cached, self.engine, key)
        if not rows:
            rows = await timed("external.2gis", self.find(lat, lon))
            # Пустую выдачу не кэшируем: иначе один таймаут 2ГИС лишает
            # пользователя заведений на все пять минут жизни записи.
            if rows:
                await asyncio.to_thread(location.cache, self.engine, key, rows)
        return {"nearby": rows}

    async def profile(self, state):
        req = state["request"]
        data = {
            k: req[k]
            for k in (
                "user_id",
                "liked",
                "history",
                "hidden",
                "avoid",
                "prefer",
                "vegetarian",
                "no_spicy",
                "satiety_bias",
                "comment",
            )
            if k in req
        }
        key = json.dumps(data, sort_keys=True, ensure_ascii=False)
        result = self.profiles.get(key)
        if result is None:
            result = await asyncio.to_thread(preference.base_profile, self.engine, data)
            if self.use_model:
                result = await preference.parse_comment(
                    lambda s, d: timed("llm.profile", self.model(s, d)), result
                )
            elif result.get("comment"):
                trace.get()["warnings"].append("model_unconfigured")
            self.profiles.put(key, result, time.time() + 300)
        elif not self.use_model and result.get("comment"):
            trace.get()["warnings"].append("model_unconfigured")
        return {"profile": result}

    async def menu(self, state):
        matches = await asyncio.to_thread(match_places, self.engine, state["nearby"])
        req = state["request"]
        own = await asyncio.to_thread(db_nearby, self.engine, req["lat"], req["lon"])
        for rid, place in own.items():
            matches.setdefault(rid, place)
        if not matches:
            return {"matches": {}, "menus": {}}

        def revision():
            with self.engine.connect() as conn:
                return conn.scalar(sa.select(sa.func.max(imports.c.id)))

        key = (tuple(sorted(matches)), await asyncio.to_thread(revision))
        menus = self.menus.get(key)
        if menus is None:
            menus = await timed(
                "tool.get_menu_batch",
                asyncio.to_thread(get_menu_batch, self.engine, list(matches)),
            )
            expiry = min(
                (d["expires_at"] for group in menus.values() for d in group["dishes"]),
                default=time.time() + 5,
            )
            self.menus.put(key, menus, min(expiry, time.time() + 300))
        return {"menus": menus, "matches": matches}

    async def sets(self, state):
        flat = [d for group in state["menus"].values() for d in group["dishes"]]
        req = state["request"]
        sets = await asyncio.to_thread(
            build_sets, flat, state["profile"], req["hunger"], req["budgets"]
        )
        return {"sets": sets}

    async def rank(self, state):
        # Порядок по голоду остаётся последним шагом. Модель, если ключ задан,
        # только сужает пул кандидатов и не подменяет каталог.
        candidates = state["sets"]
        if self.use_model:
            candidates = await ranking.rank_sets(
                lambda s, d: timed("llm.ranking", self.model(s, d)),
                candidates,
                state["profile"],
                state["request"]["hunger"],
            )
        ordered = order_sets(candidates, state["request"]["hunger"], state["profile"])
        return {"ranked": {b: sets[:15] for b, sets in ordered.items()}}

    async def validate(self, state):
        ranked = state["ranked"]
        valid = (
            await timed(
                "tool.validate_batch", asyncio.to_thread(validated, self.engine, ranked)
            )
            if any(ranked.values())
            else {}
        )
        return {"valid": valid}

    async def run(self, req):
        start = time.perf_counter()
        metrics = {"ms": {"connection": 0}, "calls": {}, "warnings": []}
        token = trace.set(metrics)
        try:
            state = await asyncio.wait_for(self.graph.ainvoke({"request": req}), 22)
        except TimeoutError:
            metrics["warnings"].append("pipeline_timeout")
            state = {}
        finally:
            trace.reset(token)
        valid = state.get("valid", {})
        nearby, matches = state.get("nearby", []), state.get("matches", {})
        warnings = list(dict.fromkeys(metrics["warnings"]))
        degraded = bool(warnings)
        # Свой каталог может выручить, когда 2ГИС пуст, поэтому пустой лентой
        # считаем только случай, когда не нашлось ни заведений, ни совпадений.
        if not nearby and not matches and not warnings:
            warnings.append("nothing_nearby")
        elif (nearby or matches) and not state.get("menus"):
            warnings.append("no_menu")
        elif state.get("menus") and not any(valid.values()):
            warnings.append("no_sets")
        metrics["ms"]["total"] = round((time.perf_counter() - start) * 1000, 2)
        log.info("recommendation %s", metrics)
        eligible_ids = {
            s["restaurant_id"]
            for items in state.get("sets", {}).values()
            for s in items
        }
        eligible = [
            {
                "restaurant_id": rid,
                "name": state["menus"][rid]["restaurant"]["name"],
                "distance_m": matches[rid].get("distance_m"),
            }
            for rid in eligible_ids
        ]
        return dict(
            sets_by_budget=valid,
            matches=matches,
            places=nearby,
            eligible_restaurants=eligible,
            warnings=warnings,
            degraded=degraded,
            timings_ms=metrics["ms"],
            calls=metrics["calls"],
        )
