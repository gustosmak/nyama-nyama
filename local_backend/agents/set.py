"""Construct bounded, reproducible sets from the current catalog."""

from collections import defaultdict
from itertools import product
from agents.roles import item_role, role

TEMPLATES = {
    "snack": ("dessert", "drink"),
    "basic": ("main", "drink"),
    "standard": ("main", "drink", "side"),
    "maxi": ("main", "drink", "side", "dessert"),
    "mini": ("main", "dessert"),
}


COMBO_PREFIXES = ("комбо", "сет ", "сет:", "пара со скидкой", "набор", "ланч")
SIZE_BIG = (
    "биг", "больш", "двойн", "маэстро", "гранд", "xxl", "ростмастер", "шефролл",
    "пати", "бокс", "баскет", "ведро",
)


def kind_of(dish):
    name = dish["name"].casefold()
    kind = item_role(dish["name"])
    if name.startswith(COMBO_PREFIXES) and kind in (None, "main"):
        # «Комбо …» — уже готовый набор, а не ингредиент для своего сета.
        return "other"
    if "сироп" in name:
        return "other"
    if kind:
        return kind
    guessed = role(dish["section"])
    if guessed != "other":
        return guessed
    return dish["section_kind"] or "other"


ESTIMATE = {"main": 60, "dessert": 32, "drink": 10, "side": 25, "other": 45}


def satiety_of(dish):
    """Real calories when a source provides them, otherwise a role estimate."""
    kcal = dish.get("calories")
    if kcal is not None:
        return min(100, max(0, int(kcal) // 10)), "calories"
    kind = kind_of(dish)
    base = ESTIMATE.get(kind, 45)
    if kind == "main":
        # Размер порции нигде не хранится — грубо оцениваем по цене и названию.
        price = int(dish["price_kop"] or 0)
        if price < 150_00:
            base = 38
        elif price < 300_00:
            base = 48
        elif price < 600_00:
            base = 60
        else:
            base = 70
        if any(word in dish["name"].casefold() for word in SIZE_BIG):
            base += 10
    return min(100, max(0, base)), "estimate"


def tier_preference(goal):
    """Pick the shape of the set first, calories only refine it."""
    if goal < 30:
        return ("snack", "mini", "basic", "standard", "maxi", "max")
    if goal < 60:
        return ("basic", "mini", "snack", "standard", "maxi", "max")
    if goal < 85:
        return ("standard", "basic", "mini", "maxi", "snack", "max")
    return ("maxi", "standard", "basic", "mini", "snack", "max")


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
            role=kind_of(d),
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
    levels = [satiety_of(d) for d in parts]
    satiety = min(100, sum(level for level, _ in levels))
    satiety_source = (
        "calories" if all(kind == "calories" for _, kind in levels) else "estimate"
    )
    return dict(
        set_id=f"{rid}-{tier}-" + "-".join(str(i["dish_id"]) for i in items),
        restaurant_id=rid,
        restaurant_name=parts[0]["restaurant_name"],
        tier=tier,
        items=items,
        expires_at=min(d["expires_at"] for d in parts),
        total_calories=calories,
        satiety=satiety,
        satiety_source=satiety_source,
        total_price_kop=sum(i["price_kop"] for i in items),
    )


def build_sets(all_dishes, profile, hunger, budgets):
    goal = target(hunger, profile.get("satiety_bias"))
    tier_order = tier_preference(goal)
    groups = defaultdict(lambda: defaultdict(list))
    for dish in all_dishes:
        if marked(dish, profile.get("avoid", []) + profile.get("hidden", [])):
            continue
        if profile.get("vegetarian") and dish["is_veg"] is not True:
            continue
        if profile.get("no_spicy") and dish["is_spicy"] is not False:
            continue
        kind = kind_of(dish)
        affinity = sum(
            marked(dish, profile.get(field, [])) * weight
            for field, weight in (("liked", 3), ("prefer", 2), ("history", 1))
        )
        groups[dish["restaurant_id"]][kind].append((dish, affinity))
    result = {b: [] for b in budgets}
    if not budgets:
        return result
    for group in groups.values():
        if not group["main"]:
            continue
        # Держим и самое дешёвое, и самое дорогое, и «под голод» — чтобы
        # под каждый бюджет находились сеты у верхней границы, а не только копеечные.
        pools = {}
        for kind, entries in group.items():
            cheap = sorted(entries, key=lambda x: (x[0]["price_kop"], x[0]["id"]))[:1]
            preferred = sorted(
                entries,
                key=lambda x: (-x[1], abs(satiety_of(x[0])[0] - goal), x[0]["id"]),
            )[:2]
            expensive = sorted(entries, key=lambda x: (-x[0]["price_kop"], x[0]["id"]))[:1]
            pools[kind] = list(
                {d["id"]: (d, w) for d, w in cheap + preferred + expensive}.values()
            )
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
                score = abs(candidate["satiety"] - goal)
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
            # Профессиональная выдача: 3 варианта не «что дешевле», а ближе к
            # бюджету (ориентир 80% суммы), с сохранением попадания в голод.
            budget_target = int(budget * 0.8)
            used_mains, used_tiers = set(), set()
            for _ in range(min(3, len(eligible))):
                best = min(
                    range(len(eligible)),
                    key=lambda i: (
                        eligible[i][1]["items"][0]["dish_id"] in used_mains,
                        eligible[i][1]["tier"] in used_tiers,
                        tier_order.index(eligible[i][1]["tier"]),
                        abs(eligible[i][1]["satiety"] - goal),
                        abs(eligible[i][1]["total_price_kop"] - budget_target),
                        eligible[i][1]["set_id"],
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


def order_sets(sets_by_budget, hunger, profile):
    """Deterministic hunger-aware ordering used when the ranking model is down."""
    goal = target(hunger, profile.get("satiety_bias"))
    tier_order = tier_preference(goal)
    return {
        budget: sorted(
            sets,
            key=lambda s: (
                tier_order.index(s["tier"]),
                abs(s["satiety"] - goal),
                s["total_price_kop"],
                s["set_id"],
            ),
        )
        for budget, sets in sets_by_budget.items()
    }
