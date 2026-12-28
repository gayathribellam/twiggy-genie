"""Static food catalogue, eligibility, distance and pricing rules."""

import json
import math
from pathlib import Path


def load(name):
    with (Path(__file__).resolve().parents[1] / "data" / (name + ".json")).open(encoding="utf8") as f:
        return {x["id"]: x for x in json.load(f)}


restaurants, dishes = load("restaurants"), load("dishes")
for r in restaurants.values():
    r.pop("description")
cities = sorted({r["city"] for r in restaurants.values()})


def norm(a):
    a = a.lower().strip().replace(" ", "_").replace("-", "_").rstrip("s")
    return {
        "milk": "dairy",
        "nut": "tree_nut",
        "treenut": "tree_nut",
        "groundnut": "peanut",
        "wheat": "gluten",
        "soya": "soy",
    }.get(a, a)


def safe(d, p):
    diet = p["diet"]
    blocked = {norm(a) for a in p["allergens"]}
    if "tree_nut" in blocked:
        blocked.add("peanut")
    return (
        (
            diet == "nonveg"
            or d["veg_type"] == "veg"
            or (diet == "eggetarian" and d["veg_type"] == "egg")
        )
        and (diet != "jain" or d["jain_friendly"])
        and not blocked.intersection(map(norm, d["allergens"]))
    )


centres = {}
for city in cities:
    local = [r for r in restaurants.values() if r["city"] == city]
    centres[city] = {k: sum(r[k] for r in local) / len(local) for k in ("lat", "lng")}


def eta(d, p):
    r = restaurants[d["restaurant_id"]]

    def coord(k):
        return p[k] if p[k] is not None else centres[p["city"]][k]

    a, b = map(math.radians, [r["lat"], coord("lat")])
    h = (
        math.sin((a - b) / 2) ** 2
        + math.cos(a)
        * math.cos(b)
        * math.sin(math.radians(r["lng"] - coord("lng")) / 2) ** 2
    )
    distance_km = 2 * 6371 * math.asin(math.sqrt(min(1, h)))
    travel_minutes = math.ceil(distance_km * 60 / 20)
    return d["prep_minutes"] + travel_minutes


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def item(d, p):
    r = restaurants[d["restaurant_id"]]
    check(r["city"] == p["city"] and r["is_open"], "Restaurant unavailable")
    check(safe(d, p), "Diet or allergen conflict")
    return dict(d, restaurant=r["name"], eta=eta(d, p))


def cart(s):
    items = [
        dict(item(dishes[k], s["profile"]), quantity=q) for k, q in s["cart"].items()
    ]
    return {
        "items": items,
        "total": sum(x["quantity"] * x["price"] for x in items),
        "eta": max([x["eta"] for x in items] or [0]),
    }
