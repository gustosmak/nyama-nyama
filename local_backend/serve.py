import asyncio
from contextlib import asynccontextmanager
from decimal import Decimal
import logging
import time
import httpx
import sqlalchemy as sa
import uvicorn
from fastapi import FastAPI
from pydantic import BaseModel, Field
from agents.orchestrator import Pipeline, trace
from agents.set import satiety_of
from agents.matching import distance_m, normalized
from database.store import open_engine, migrate, get_menu_batch
from database.schema_v1 import restaurants


class Coordinates(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class Category(BaseModel):
    amount: Decimal = Field(gt=0, le=20_000_000, decimal_places=2, allow_inf_nan=False)


class Request(BaseModel):
    coordinates: Coordinates | None = None
    categories: list[Category] = Field(default_factory=list, max_length=12)
    frames: list[Category] = Field(default_factory=list, max_length=12)
    hunger: int | str = 50
    phrase: str = ""
    user_id: int | str | None = None
    comment: str = Field("", max_length=2000)
    liked: list[dict | str | int] = Field(default_factory=list, max_length=300)
    hidden: list[dict | str | int] = Field(default_factory=list, max_length=300)
    history: list[dict | str | int] = Field(default_factory=list, max_length=300)
    avoid: list[str] = Field(default_factory=list, max_length=100)
    prefer: list[str] = Field(default_factory=list, max_length=100)
    vegetarian: bool = False
    no_spicy: bool = False
    satiety_bias: str = "any"


def cards(result):
    offers, seen = {}, set()
    for candidates in result["sets_by_budget"].values():
        for candidate in candidates:
            sid, rid = candidate["set_id"], candidate["restaurant_id"]
            if sid in seen:
                continue
            seen.add(sid)
            place = result["matches"][rid]
            card = offers.setdefault(
                rid,
                dict(
                    restaurant_id=rid,
                    name=candidate["restaurant_name"],
                    travelTime="",
                    distanceMeters=place.get("distance_m"),
                    sets=[],
                ),
            )
            card["sets"].append(candidate)
    return list(offers.values())


def make_app(engine=None, find=None, model=None):
    engine = engine or open_engine()

    async def request_started(request):
        metrics = trace.get(None)
        if metrics is not None:
            name = "http." + str(request.url.host)
            metrics["calls"][name] = metrics["calls"].get(name, 0) + 1
            request.extensions["nyama_started"] = time.perf_counter()

    async def response_received(response):
        start = response.request.extensions.get("nyama_started")
        if start is not None:
            name = "headers." + str(response.request.url.host)
            values = trace.get()["ms"]
            values[name] = round(
                values.get(name, 0) + (time.perf_counter() - start) * 1000, 2
            )

    @asynccontextmanager
    async def lifespan(app):
        logging.getLogger("httpx").setLevel(logging.WARNING)
        await asyncio.to_thread(migrate, engine)
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(2.2, connect=0.8),
            event_hooks={"request": [request_started], "response": [response_received]},
        ) as client:
            app.state.pipeline = Pipeline(engine, client, find, model)
            yield
        engine.dispose()

    app = FastAPI(title="Няма-Няма", lifespan=lifespan)

    from database.api import account_routes

    app.include_router(account_routes(engine))

    @app.post("/recommend")
    async def recommend(request: Request):
        if request.coordinates is None:
            return dict(
                offers=[],
                sets_by_budget={},
                warnings=["coordinates_required"],
                places=[],
                degraded=False,
                fromDatabase=True,
            )
        req = request.model_dump(exclude={"coordinates", "categories", "frames"})
        req.update(
            lat=request.coordinates.latitude,
            lon=request.coordinates.longitude,
            budgets=list(
                dict.fromkeys(
                    int(c.amount * 100) for c in request.categories or request.frames
                )
            )
            or [30000, 50000, 100000],
        )
        result = await app.state.pipeline.run(req)
        result["offers"] = cards(result)
        result["valid_until"] = min(
            (
                s["expires_at"]
                for sets in result["sets_by_budget"].values()
                for s in sets
            ),
            default=0,
        )
        result.pop("matches")
        return dict(result, fromDatabase=True)

    @app.get("/menu")
    def menu():
        menus = get_menu_batch(engine)

        def enrich(dish):
            level, source = satiety_of(dish)
            return dict(dish, satiety=level, satiety_source=source)

        return {
            "offers": [
                dict(
                    restaurant_id=rid,
                    name=m["restaurant"]["name"],
                    dishes=[enrich(d) for d in m["dishes"]],
                )
                for rid, m in menus.items()
            ]
        }

    @app.get("/sections")
    def section(restaurant: str, dish: str):
        with engine.connect() as conn:
            ids = conn.scalars(
                sa.select(restaurants.c.id).where(
                    restaurants.c.normalized_name == normalized(restaurant)
                )
            ).all()
        return {
            "sections": sorted(
                {
                    d["section"]
                    for m in get_menu_batch(engine, ids).values()
                    for d in m["dishes"]
                    if d["name"].casefold() == dish.casefold()
                }
            )
        }

    @app.get("/locate")
    async def locate(restaurant: str, latitude: float, longitude: float):
        from agents import location

        key = f"{latitude:.5f},{longitude:.5f}"
        places = await asyncio.to_thread(location.cached, engine, key)
        if places is None:
            try:
                places = await asyncio.wait_for(
                    app.state.pipeline.find(latitude, longitude), 2.6
                )
            except Exception:
                return {"warning": "location_failed"}
        hits = [p for p in places if normalized(p["name"]) == normalized(restaurant)]
        if not hits:
            return {"warning": "place_not_found"}
        best = min(
            hits, key=lambda p: distance_m(latitude, longitude, p["lat"], p["lon"])
        )
        return {"lat": best["lat"], "lon": best["lon"]}

    return app


app = make_app()
if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    uvicorn.run(app, host="0.0.0.0", port=8765)
