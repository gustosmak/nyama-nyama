import time
from datetime import datetime
from typing import Literal
import sqlalchemy as sa
from pydantic import (
    BaseModel,
    Field,
    HttpUrl,
    StrictBool,
    StrictInt,
    StringConstraints,
    model_validator,
)
from typing_extensions import Annotated
from database.schema_v1 import branches, dishes, imports, restaurants, sections
from agents.matching import normalized
from agents.roles import role

Text = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
]


class Place(BaseModel):
    name: Text
    address: Text
    lat: float | None = Field(None, ge=-90, le=90)
    lon: float | None = Field(None, ge=-180, le=180)
    gis_id: str | None = None
    osm_type: str | None = None
    osm_id: str | None = None


class Item(BaseModel):
    name: Text
    section: Text
    kind: Literal["main", "drink", "side", "dessert", "other"] | None = None
    price_kop: StrictInt = Field(gt=0, le=2_000_000_000)
    calories: StrictInt | None = Field(None, ge=0)
    description: str | None = None
    is_spicy: StrictBool | None = None
    is_veg: StrictBool | None = None
    image_url: HttpUrl | None = None


class Snapshot(BaseModel):
    restaurant: Place
    source: Literal["manual", "official", "open", "2gis", "menio"]
    source_url: HttpUrl
    fetched_at: datetime
    # 24-72 h is the production freshness policy; the wider ceiling lets a
    # one-off demo snapshot be frozen for a year instead of expiring mid-term.
    ttl_hours: int = Field(48, ge=24, le=8760)
    is_verified: Literal[True]
    dishes: list[Item] = Field(min_length=1, max_length=20000)

    @model_validator(mode="after")
    def dated(self):
        if (
            self.fetched_at.tzinfo is None
            or self.fetched_at.timestamp() > time.time() + 60
        ):
            raise ValueError("fetched_at must be an observed timestamp with timezone")
        return self


def upsert(conn, table, keys, values):
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert

    insert = sqlite_insert if conn.dialect.name == "sqlite" else pg_insert
    stmt = insert(table).values(**keys, **values)
    stmt = stmt.on_conflict_do_update(index_elements=list(keys), set_=values)
    return conn.execute(stmt.returning(table.c.id)).scalar_one()


def save_snapshot(engine, snapshot, raw):
    now = int(time.time())
    fetched = int(snapshot.fetched_at.timestamp())
    stamp = dict(
        source=snapshot.source,
        source_url=str(snapshot.source_url),
        fetched_at=fetched,
        updated_at=now,
        expires_at=fetched + 3600 * snapshot.ttl_hours,
    )
    place = snapshot.restaurant.model_dump(exclude_none=True)
    if stamp["expires_at"] <= now:
        raise ValueError(
            "Snapshot expired. Verify the menu at its source before importing."
        )
    with engine.begin() as conn:
        rid = upsert(
            conn,
            restaurants,
            {
                "normalized_name": normalized(place["name"]),
                "address": place.pop("address"),
            },
            dict(**place, **stamp, menu_unknown=False),
        )
        latest = conn.scalar(
            sa.select(sa.func.max(imports.c.fetched_at)).where(
                imports.c.restaurant_id == rid
            )
        )
        if latest is not None and latest > fetched:
            raise ValueError("An even newer snapshot is already installed")
        upsert(
            conn,
            branches,
            {"restaurant_id": rid, "address": snapshot.restaurant.address},
            dict(lat=place.get("lat"), lon=place.get("lon"), is_active=True),
        )
        conn.execute(
            dishes.update()
            .where(dishes.c.restaurant_id == rid)
            .values(is_available=False)
        )
        seen = {}
        kinds = {}
        for item in snapshot.dishes:
            kind = item.kind or role(item.section)
            if kinds.setdefault(item.section, kind) != kind:
                raise ValueError("Conflicting section kinds")
            key = (item.name.casefold(), item.section.casefold())
            if key in seen:
                if seen[key] != item:
                    raise ValueError("Conflicting duplicate dish")
                continue
            seen[key] = item
            sid = upsert(
                conn,
                sections,
                {"restaurant_id": rid, "name": item.section},
                {"kind": kind},
            )
            data = item.model_dump(mode="json", exclude={"section", "kind", "name"})
            upsert(
                conn,
                dishes,
                dict(restaurant_id=rid, section_id=sid, name=item.name),
                dict(**data, **stamp, is_available=True, is_verified=True),
            )
        conn.execute(imports.insert().values(restaurant_id=rid, raw=raw, **stamp))
        return rid
