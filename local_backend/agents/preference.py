import sqlalchemy as sa
from database.schema_v1 import dishes, restaurants, sections


def enrich(engine, items):
    pairs = {
        (m["restaurant"], m.get("name") or m.get("dish"))
        for m in items
        if isinstance(m, dict) and m.get("restaurant")
    }
    if not pairs:
        return items
    stmt = (
        sa.select(
            restaurants.c.name,
            dishes.c.name.label("dish"),
            sections.c.name.label("section"),
            dishes.c.id,
        )
        .select_from(
            dishes.join(restaurants).join(
                sections, sections.c.id == dishes.c.section_id
            )
        )
        .where(sa.tuple_(restaurants.c.name, dishes.c.name).in_(pairs))
    )
    with engine.connect() as conn:
        rows = {
            (r.name, r.dish): dict(section=r.section, dish_id=r.id)
            for r in conn.execute(stmt)
        }
    return [
        dict(
            m,
            **{
                k: v
                for k, v in rows.get(
                    (m.get("restaurant"), m.get("name") or m.get("dish")), {}
                ).items()
                if k not in m
            },
        )
        if isinstance(m, dict)
        else m
        for m in items
    ]


def base_profile(engine, data):
    profile = {
        field: enrich(engine, data.get(field, []))
        for field in ("liked", "history", "hidden")
    }
    for field in (
        "prefer",
        "avoid",
        "vegetarian",
        "no_spicy",
        "satiety_bias",
        "comment",
    ):
        if field in data:
            profile[field] = data[field]
    return profile


async def parse_comment(model, profile):
    if not profile.get("comment"):
        return profile
    result = await model(
        "Extract food preferences. Return JSON with prefer and avoid (arrays of literal dish or section names), "
        "vegetarian and no_spicy (booleans), satiety_bias (low, medium, high or any).",
        profile["comment"],
    )
    out = profile.copy()
    for key in ("prefer", "avoid"):
        values = result.get(key, [])
        if isinstance(values, list):
            out[key] = (
                list(out.get(key, [])) + [v for v in values if isinstance(v, str)][:30]
            )
    for key in ("vegetarian", "no_spicy"):
        out[key] = out.get(key, False) or result.get(key) is True
    if result.get("satiety_bias") in ("low", "medium", "high"):
        out["satiety_bias"] = result["satiety_bias"]
    return out
