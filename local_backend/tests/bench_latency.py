"""Run from local_backend: python -m tests.bench_latency"""

import asyncio
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from fastapi.testclient import TestClient
from database.store import open_engine, migrate
from serve import make_app
from tests.test_catalog import snapshot, persist


def run():
    with TemporaryDirectory() as temp:
        engine = open_engine(f"sqlite:///{Path(temp) / 'bench.db'}")
        migrate(engine)
        data = snapshot()
        persist(engine, data)

        async def locate(*_):
            await asyncio.sleep(0.02)
            return [dict(data["restaurant"], gis_id="test", distance_m=70)]

        async def model(_, payload):
            await asyncio.sleep(0.02)
            if isinstance(payload, str):
                return {"prefer": ["Бургеры"]}
            return {
                b: [s["id"] for s in sets] for b, sets in payload["candidates"].items()
            }

        request = dict(
            coordinates=dict(latitude=55.7, longitude=37.6),
            comment="Бургер",
            categories=[{"amount": b} for b in (200, 500, 800)],
        )
        with TestClient(make_app(engine, locate, model)) as client:
            rows = []
            for i in range(41):
                start = perf_counter()
                r = client.post("/recommend", json=request)
                elapsed = round((perf_counter() - start) * 1000, 2)
                r.raise_for_status()
                body = r.json()
                assert body["offers"] and not body["degraded"]
                rows.append(dict(http=elapsed, **body["timings_ms"]))
            warm = rows[1:]
            p95 = {
                key: sorted(r.get(key, 0) for r in warm)[
                    math.ceil(len(warm) * 0.95) - 1
                ]
                for key in warm[0]
            }
            print(
                json.dumps(
                    dict(
                        first=rows[0],
                        warm_runs=len(warm),
                        warm_p95=p95,
                        warm_calls=body["calls"],
                    ),
                    indent=2,
                )
            )
            assert rows[0]["http"] < 25000 and p95["http"] < 10000
            assert (
                max(
                    r.get(k, 0)
                    for r in rows
                    for k in (
                        "location",
                        "preference",
                        "menu",
                        "set",
                        "ranking",
                        "validator",
                    )
                )
                < 5000
            )


if __name__ == "__main__":
    run()
