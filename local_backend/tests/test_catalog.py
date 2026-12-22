import asyncio
import copy
from datetime import datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from agents.matching import match_places, normalized
from agents.orchestrator import Pipeline
from agents.roles import role
from agents.set import build_sets
from agents.validator import validated
from database.schema_v1 import dishes
from database.store import get_menu_batch, open_engine, migrate
from ingestion.catalog import Snapshot, save_snapshot
from ingestion.providers import parse
from serve import make_app


def snapshot():
    return dict(
        restaurant=dict(
            name="Тестовое кафе Имбирь", address="ул. Учебная, 1", lat=55.7, lon=37.6
        ),
        source="manual",
        source_url="https://example.org/test-menu",
        fetched_at=datetime.now(timezone.utc).isoformat(),
        ttl_hours=24,
        is_verified=True,
        dishes=[
            dict(
                name=name,
                section=section,
                price_kop=price,
                calories=cal,
                is_veg=veg,
                is_spicy=False,
            )
            for name, section, price, cal, veg in [
                ("Паста", "Горячее", 15099, 280, True),
                ("Бургер", "Бургеры", 22000, 600, False),
                ("Чай", "Напитки", 4901, 10, True),
                ("Морс", "Напитки", 5700, 50, True),
                ("Рис", "Гарниры", 6500, 150, True),
                ("Пирог", "Десерты", 8800, None, True),
            ]
        ],
    )


def persist(engine, data):
    raw = json.dumps(data, ensure_ascii=False).encode()
    return save_snapshot(engine, Snapshot.model_validate(data), raw)


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.engine = open_engine(f"sqlite:///{self.temp.name}/catalog.db")
        migrate(self.engine)
        self.data = snapshot()
        self.rid = persist(self.engine, self.data)
        self.place = dict(self.data["restaurant"], gis_id="2gis-branch", distance_m=70)
        self.req = dict(
            lat=55.7, lon=37.6, budgets=[20000, 50000, 80000], hunger=50, comment=""
        )

    def tearDown(self):
        self.engine.dispose()
        self.temp.cleanup()

    def items(self):
        return get_menu_batch(self.engine, [self.rid])[self.rid]["dishes"]

    def test_html(self):
        meta = self.data.copy()
        del meta["dishes"]
        raw = (Path(__file__).parent / "fixtures/menu.html").read_bytes()
        parsed = parse(raw, meta)
        self.assertEqual([i.price_kop for i in parsed.dishes], [15099, 4901])
        with self.assertRaises(ValueError):
            parse(b"<html>markup changed</html>", meta)

    def test_refresh_stable_ids_and_removed_items(self):
        old = self.items()[0]
        self.data["dishes"] = [dict(self.data["dishes"][0], price_kop=44444)]
        self.assertEqual(self.rid, persist(self.engine, self.data))
        (new,) = self.items()
        self.assertEqual((new["id"], new["price_kop"]), (old["id"], 44444))

    def test_invalid_snapshot_rolls_back(self):
        self.data["dishes"].append(dict(self.data["dishes"][0], price_kop=3))
        with self.assertRaises(ValueError):
            persist(self.engine, self.data)
        self.assertEqual(len(self.items()), 6)

    def test_rejects_stale_and_unverified(self):
        for changes in (
            dict(is_verified=False),
            dict(fetched_at="2020-01-01T00:00:00Z"),
        ):
            with self.assertRaises(ValueError):
                persist(self.engine, dict(self.data, **changes))
        with self.engine.begin() as c:
            c.execute(dishes.update().values(expires_at=1))
        self.assertEqual(get_menu_batch(self.engine, [self.rid]), {})

    def test_matching(self):
        self.assertEqual(normalized("ООО Кафе Имбирь"), normalized("Imbir"))
        place = dict(self.place, name="Тестовее Имбирь", address="")
        self.assertEqual(list(match_places(self.engine, [place])), [self.rid])
        self.assertEqual(
            match_places(self.engine, [dict(place, gis_id="other", lat=60)]), {}
        )
        self.assertEqual(
            list(match_places(self.engine, [dict(place, name="Renamed", lat=60)])),
            [self.rid],
        )

    def test_roles(self):
        self.assertEqual(
            [
                role(n)
                for n in ("Супы-гарниры", "Горячие блюда", "Соки", "Мороженое", "Акции")
            ],
            ["side", "main", "drink", "dessert", "other"],
        )

    def test_budget_and_preferences(self):
        sets = build_sets(
            self.items(),
            {
                "vegetarian": True,
                "hidden": [{"restaurant": self.place["name"], "name": "Морс"}],
                "avoid": ["Гарниры"],
            },
            50,
            [19999, 20000, 80000],
        )
        self.assertEqual(sets[19999], [])
        self.assertEqual(sets[20000][0]["total_price_kop"], 20000)
        for budget, candidates in sets.items():
            for s in candidates:
                self.assertLessEqual(s["total_price_kop"], budget)
                self.assertEqual([i["name"] for i in s["items"]], ["Паста", "Чай"])

    def test_variants_and_canonical_validation(self):
        b = 80000
        results = build_sets(self.items(), {}, 50, [b])
        candidates = results[b]
        self.assertEqual(len(candidates), 3)
        self.assertEqual(len({s["items"][0]["dish_id"] for s in candidates}), 2)
        self.assertEqual(validated(self.engine, results), results)
        good = candidates[0]
        bad = copy.deepcopy(good)
        bad["items"][1] = bad["items"][0]
        for candidate in (
            bad,
            dict(good, set_id="invented"),
            dict(good, total_price_kop=1),
        ):
            self.assertEqual(validated(self.engine, {b: [candidate]})[b], [])
        self.assertEqual(validated(self.engine, {1: [good]})[1], [])
        with self.engine.begin() as c:
            c.execute(dishes.update().values(price_kop=99999))
        self.assertEqual(validated(self.engine, results)[b], [])

    def test_missing_drink_and_foreign_restaurant(self):
        rows = self.items()
        for d in rows:
            if d["section_kind"] == "drink":
                d["restaurant_id"] = 2
        self.assertFalse(build_sets(rows, {}, 50, [50000])[50000])

    def test_http_end_to_end_and_call_counts(self):
        async def find(lat, lon):
            return [self.place]

        async def model(_, data):
            if isinstance(data, str):
                return {"prefer": ["Горячее"]}
            return {
                b: [s["id"] for s in sets] for b, sets in data["candidates"].items()
            }

        app = make_app(self.engine, find, model)
        body = dict(
            coordinates=dict(latitude=55.7, longitude=37.6),
            categories=[{"amount": 200}, {"amount": 500}],
            comment="Паста",
        )
        with TestClient(app) as c:
            for i in range(2):
                r = c.post("/recommend", json=body)
                self.assertEqual(r.status_code, 200, r.text)
                data = r.json()
                self.assertEqual(data["warnings"], [])
                self.assertTrue(data["offers"][0]["sets"])
                calls = data["calls"]
                self.assertEqual(calls["llm.ranking"], 1)
                self.assertEqual(calls["tool.validate_batch"], 1)
                for name in ("external.2gis", "tool.get_menu_batch", "llm.profile"):
                    self.assertEqual(calls.get(name, 0), 1 - i)
                self.assertTrue(
                    all(t < 5000 for k, t in data["timings_ms"].items() if k != "total")
                )
            self.assertTrue(c.get("/menu").json()["offers"])
            self.assertEqual(
                c.get(
                    "/sections",
                    params={"restaurant": self.place["name"], "dish": "Чай"},
                ).json()["sections"],
                ["Напитки"],
            )
            self.assertEqual(c.post("/recommend", json={}).json()["offers"], [])
            self.assertEqual(
                c.post(
                    "/recommend", json={**body, "categories": [{"amount": "1.001"}]}
                ).status_code,
                422,
            )

    def test_unknown_place_and_empty_location(self):
        async def run():
            for idx, places in enumerate(
                ([], [dict(self.place, name="Unknown", lat=70)])
            ):

                async def locate(*_):
                    return places

                obj = Pipeline(self.engine, None, locate)
                result = await obj.run(dict(self.req, lat=60 + idx))
                self.assertFalse(any(result["sets_by_budget"].values()))
                self.assertIn(("nothing_nearby", "no_menu")[idx], result["warnings"])

        asyncio.run(run())

    def test_hallucinated_ranking_cannot_change_catalog(self):
        async def run():
            async def locate(*args):
                return [self.place]

            async def wrong(*args):
                return {"20000": ["invented"]}

            r = await Pipeline(self.engine, None, locate, wrong).run(self.req)
            self.assertTrue(r["degraded"])
            self.assertIn("ranking_failed", r["warnings"])
            self.assertTrue(r["sets_by_budget"][20000])
            self.assertEqual(len(self.items()), 6)

        asyncio.run(run())

    def test_timeout_and_validator_closed(self):
        async def run():
            async def locate(*args):
                return [self.place]

            async def slow(*args):
                await asyncio.sleep(20)

            p = Pipeline(self.engine, None, locate, slow)
            r = await p.run(self.req)
            self.assertLess(r["timings_ms"]["total"], 14000)
            self.assertTrue(any(r["sets_by_budget"].values()))
            with patch(
                "agents.orchestrator.validated", side_effect=RuntimeError("unavailable")
            ):
                p.use_model = False
                r = await p.run(self.req)
                self.assertTrue(r["degraded"])
                self.assertFalse(any(r["sets_by_budget"].values()))

        asyncio.run(run())

    def test_accounts_and_orders_use_catalog_price(self):
        with TestClient(make_app(self.engine)) as c:
            account = {"email": "hello@example.org", "password": "long-test-password"}
            self.assertEqual(c.post("/auth/register", json=account).status_code, 200)
            token = c.post(
                "/auth/token",
                data={"username": account["email"], "password": account["password"]},
            ).json()["access_token"]
            headers = {"Authorization": "Bearer " + token}
            r = c.post(
                "/orders/",
                headers=headers,
                json={"dish_id": self.items()[0]["id"], "price": 0},
            )
            self.assertEqual(r.json()["price_kop"], 15099)
            self.assertEqual(len(c.get("/orders/", headers=headers).json()), 1)
            self.assertEqual(c.get("/orders/").status_code, 401)

    def test_legacy_catalog_isolated(self):
        engine = open_engine(f"sqlite:///{self.temp.name}/old.db")
        with engine.begin() as c:
            c.exec_driver_sql(
                "CREATE TABLE restaurants(id integer primary key, name text)"
            )
            c.exec_driver_sql(
                "CREATE TABLE dishes(id integer primary key, restaurant_id integer references restaurants(id), generated int)"
            )
            c.exec_driver_sql("INSERT INTO restaurants VALUES(1,'legacy')")
            c.exec_driver_sql("INSERT INTO dishes VALUES(1,1,1)")
        migrate(engine)
        migrate(engine)
        self.assertEqual(get_menu_batch(engine), {})
        with engine.connect() as c:
            self.assertEqual(
                c.exec_driver_sql("SELECT count(*) FROM legacy_dishes").scalar(), 1
            )
        engine.dispose()


if __name__ == "__main__":
    unittest.main()
