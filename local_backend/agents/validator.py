from agents.set import TEMPLATES, kind_of, pack
from database.store import get_menu_batch


def validated(engine, ranked):
    ids = {s["restaurant_id"] for sets in ranked.values() for s in sets}
    menus = get_menu_batch(engine, ids) if ids else {}
    catalog = {rid: {d["id"]: d for d in menu["dishes"]} for rid, menu in menus.items()}
    output = {}
    for budget, candidates in ranked.items():
        output[budget] = []
        for candidate in candidates:
            clean = validate_one(candidate, budget, catalog)
            if clean:
                output[budget].append(clean)
    return output


def validate_one(candidate, budget, catalog):
    try:
        items = candidate["items"]
        tier = candidate["tier"]
        ids = [i["dish_id"] for i in items]
        if any(type(i) is not int for i in ids) or len(set(ids)) != len(ids):
            return None
        parts = [catalog[candidate["restaurant_id"]][i] for i in ids]
        roles = tuple(kind_of(d) for d in parts)
        if roles != TEMPLATES[tier] and not (
            tier == "maxi" and roles == ("main", "drink", "main", "dessert")
        ):
            return None
        canonical = pack(tier, parts)
        if (
            canonical["set_id"] != candidate["set_id"]
            or canonical["total_price_kop"] > budget
        ):
            return None
        if candidate["total_price_kop"] != canonical["total_price_kop"]:
            return None
        if any(
            type(i["price_kop"]) is not int or i["price_kop"] != d["price_kop"]
            for i, d in zip(items, parts)
        ):
            return None
        for submitted, current in zip(items, canonical["items"]):
            if any(
                k in submitted and submitted[k] != current[k]
                for k in ("is_veg", "is_spicy", "section", "name", "role")
            ):
                return None
        return canonical
    except (IndexError, KeyError, TypeError):
        return None
