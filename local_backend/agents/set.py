"""Construct bounded, reproducible sets from the current catalog."""

from collections import defaultdict
from itertools import product
from agents.roles import role

TEMPLATES = {
    "basic": ("main", "drink"),
    "standard": ("main", "drink", "side"),
    "maxi": ("main", "drink", "side", "dessert"),
}


def target(hunger, bias):
    try:
        base = min(100, max(0, int(hunger)))
    except (TypeError, ValueError):
        text = str(hunger).casefold()
        base = 80 if "сильн" in text else 25 if "слаб" in text else 50
    return min(100, max(0, base + {"low": -15, "high": 15}.get(bias, 0)))


def marked(dish, marks):
    for entry in marks:
        if isinstance(entry, int) and dish["id"] == entry:
            return True
        if isinstance(entry, str) and entry.casefold() in {
            dish["name"].casefold(),
            dish["section"].casefold(),
        }:
            return True
        if isinstance(entry, dict):
            if dish["id"] is not None and entry.get("dish_id") == dish["id"]:
                return True
            if (
                str(entry.get("restaurant", "")).casefold()
                == dish["restaurant_name"].casefold()
                and str(entry.get("name") or entry.get("dish") or "").casefold()
                == dish["name"].casefold()
            ):
                return True
    return False


def pack(tier, parts):
    rid = parts[0]["restaurant_id"]
    items = [
        dict(
            dish_id=d["id"],
            name=d["name"],
            role=d["section_kind"] or role(d["section"]),
            price_kop=d["price_kop"],
            calories=d["calories"],
            section=d["section"],
            is_veg=d["is_veg"],
            is_spicy=d["is_spicy"],
            source=d["source"],
            source_url=d["source_url"],
        )
        for d in parts
    ]
    calories = (
        None
        if any(i["calories"] is None for i in items)
        else sum(i["calories"] for i in items)
    )
    return dict(
        set_id=f"{rid}-{tier}-" + "-".join(str(i["dish_id"]) for i in items),
        restaurant_id=rid,
        restaurant_name=parts[0]["restaurant_name"],
        tier=tier,
        items=items,
        expires_at=min(d["expires_at"] for d in parts),
        total_calories=calories,
        satiety=None if calories is None else min(100, calories // 10),
        total_price_kop=sum(i["price_kop"] for i in items),
    )


def build_sets(all_dishes, profile, hunger, budgets):
    goal = target(hunger, profile.get("satiety_bias"))
    groups = defaultdict(lambda: defaultdict(list))
    for dish in all_dishes:
        if marked(dish, profile.get("avoid", []) + profile.get("hidden", [])):
            continue
        if profile.get("vegetarian") and dish["is_veg"] is not True:
            continue
        if profile.get("no_spicy") and dish["is_spicy"] is not False:
            continue
        kind = dish["section_kind"] or role(dish["section"])
        affinity = sum(
            marked(dish, profile.get(field, [])) * weight
            for field, weight in (("liked", 3), ("prefer", 2), ("history", 1))
        )
        groups[dish["restaurant_id"]][kind].append((dish, affinity))
    result = {b: [] for b in budgets}
    if not budgets:
        return result
    for group in groups.values():
        if not group["main"] or not group["drink"]:
            continue
        # Keep both cheapest and preferred options to bound the combination search.
        pools = {}
        for kind, entries in group.items():
            cheap = sorted(entries, key=lambda x: (x[0]["price_kop"], x[0]["id"]))[:2]
            preferred = sorted(
                entries,
                key=lambda x: (-x[1], abs((x[0]["satiety"] or 0) - goal), x[0]["id"]),
            )[:3]
            pools[kind] = list({d["id"]: (d, w) for d, w in cheap + preferred}.values())
        options = []
        for tier, roles in list(TEMPLATES.items()) + [
            ("maxi", ("main", "drink", "main", "dessert"))
        ]:
            for combo in product(*(pools.get(k, []) for k in roles)):
                parts = [entry[0] for entry in combo]
                if len({d["id"] for d in parts}) < len(parts):
                    continue
                if roles.count("main") == 2 and parts[0]["id"] > parts[2]["id"]:
                    continue
                candidate = pack(tier, parts)
                label = "Сет · " + " + ".join(i["name"] for i in candidate["items"])
                mark = dict(parts[0], name=label, id=None, section="")
                if marked(mark, profile.get("hidden", [])):
                    continue
                bonus = 8 * marked(mark, profile.get("liked", [])) + 3 * marked(
                    mark, profile.get("history", [])
                )
                if candidate["total_price_kop"] > max(budgets):
                    continue
                score = (
                    abs(
                        (
                            candidate["satiety"]
                            if candidate["satiety"] is not None
                            else goal
                        )
                        - goal
                    )
                    if candidate["satiety"] is not None
                    else 50
                )
                options.append(
                    (
                        (
                            score - bonus - 6 * sum(w for _, w in combo),
                            candidate["total_price_kop"],
                            candidate["set_id"],
                        ),
                        candidate,
                    )
                )
        options.sort(key=lambda x: x[0])
        for budget in budgets:
            eligible = [(s, c) for s, c in options if c["total_price_kop"] <= budget]
            used_mains, used_tiers = set(), set()
            for _ in range(min(3, len(eligible))):
                best = min(
                    range(len(eligible)),
                    key=lambda i: (
                        eligible[i][1]["items"][0]["dish_id"] in used_mains,
                        eligible[i][1]["tier"] in used_tiers,
                        eligible[i][0],
                    ),
                )
                quality, choice = eligible.pop(best)
                result[budget].append((quality, choice))
                used_mains.add(choice["items"][0]["dish_id"])
                used_tiers.add(choice["tier"])
    return {
        budget: [choice for _, choice in sorted(options, key=lambda item: item[0])]
        for budget, options in result.items()
    }
