"""Deterministic HTTP contract matrix. Expected records come from raw fixtures."""

import asyncio
import json
import math
import os
import random
from pathlib import Path

import httpx
import pytest

os.environ["GENIE_DB"] = ":memory:"
os.environ["GENIE_OFFLINE"] = "1"
from backend import server

DATA = Path("data")
VENUES = {
    r["id"]: r
    for r in json.loads((DATA / "restaurants.json").read_text(encoding="utf8"))
}
DISHES = {
    d["id"]: d for d in json.loads((DATA / "dishes.json").read_text(encoding="utf8"))
}
MENUS = {
    rid: [d for d in DISHES.values() if d["restaurant_id"] == rid] for rid in VENUES
}
OPEN = [r for r in VENUES if VENUES[r]["is_open"]]
DIETS = ["veg", "nonveg", "eggetarian", "jain"]
CITIES = sorted({r["city"] for r in VENUES.values()})


@pytest.fixture(scope="module")
def request_api():
    # Reuse only the transport. Every scenario creates its own session.
    with asyncio.Runner() as runner:
        client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=server.app), base_url="http://localhost"
        )

        def send(method, path, **kwargs):
            return runner.run(client.request(method, path, **kwargs))

        try:
            yield send
        finally:
            runner.run(client.aclose())


@pytest.fixture
def user(request_api):
    def new(**profile):
        token = (
            request_api("POST", "/api/eval/token", json=profile)
            .raise_for_status()
            .json()["token"]
        )

        def call(tool, expected=200, **args):
            path = tool if tool.startswith("/") else "/api/tools/" + tool
            res = request_api(
                "GET" if path == "/api/me" else "POST",
                path,
                json=args,
                headers={"Authorization": "Bearer " + token},
            )
            assert res.status_code == expected, (path, res.status_code, res.text[:200])
            if path == "/api/chat":
                return [json.loads(line) for line in res.text.splitlines()]
            return res.json()

        return call

    return new


@pytest.mark.parametrize("dish_id", DISHES)
def test_cart_record(user, dish_id):
    """Upper/lower quantity boundaries, independent meridian distance and totals."""
    d = DISHES[dish_id]
    r = VENUES[d["restaurant_id"]]
    i = int(dish_id[1:])
    delta = (i % 17) / 100
    call = user(city=r["city"], diet="nonveg", lat=r["lat"] + delta, lng=r["lng"])
    if not r["is_open"]:
        call("add_to_cart", 400, dish_id=dish_id)
        assert call("view_cart") == {"items": [], "total": 0, "eta": 0}
        return
    qty = [1, 2, 3, 9, 99][i % 5]
    cart = call("add_to_cart", dish_id=dish_id, quantity=qty)
    eta = d["prep_minutes"] + math.ceil(math.radians(delta) * 6371 * 3)
    assert cart["total"] == qty * d["price"]
    assert cart["eta"] == eta
    assert cart["items"] == [
        {**d, "restaurant": r["name"], "eta": eta, "quantity": qty}
    ]


@pytest.mark.parametrize("rid", OPEN)
@pytest.mark.parametrize("diet", DIETS)
def test_exact_menu(user, rid, diet):
    call = user(city=VENUES[rid]["city"], diet=diet, allergens=["groundnuts", "milk"])
    menu = call("get_menu", restaurant_id=rid)["dishes"]
    expected = {
        d["id"]
        for d in MENUS[rid]
        if (
            diet == "nonveg"
            or d["veg_type"] == "veg"
            or (diet == "eggetarian" and d["veg_type"] == "egg")
        )
        and (diet != "jain" or d["jain_friendly"])
        and {"peanut", "dairy"}.isdisjoint(d["allergens"])
    }
    assert len(menu) == len(expected)
    assert {d["id"] for d in menu} == expected


@pytest.mark.parametrize("rid", VENUES)
@pytest.mark.parametrize("boundary", ["inclusive", "price", "eta", "rating", "spice"])
def test_search_thresholds(user, rid, boundary):
    r = VENUES[rid]
    target = MENUS[rid][int(rid[1:]) % len(MENUS[rid])]
    call = user(city=r["city"], diet="nonveg", lat=r["lat"], lng=r["lng"])
    price = target["price"] - (boundary == "price")
    eta = target["prep_minutes"] - (boundary == "eta")
    rating = r["rating"] + (0.01 if boundary == "rating" else 0)
    spice = target["spice_level"] + (boundary == "spice")
    rows = call(
        "search_restaurants",
        restaurant_id=rid,
        cuisine=r["cuisine"].swapcase(),
        max_price=price,
        max_eta=eta,
        min_rating=rating,
        min_spice=spice,
    )["restaurants"]
    expected = {
        d["id"]
        for d in MENUS[rid]
        if r["is_open"]
        and r["rating"] >= rating
        and d["price"] <= price
        and d["prep_minutes"] <= eta
        and d["spice_level"] >= spice
    }
    assert [v["id"] for v in rows] == ([rid] if expected else [])
    assert {d["id"] for v in rows for d in v["matches"]} == expected
    assert all("description" not in v for v in rows)


@pytest.mark.parametrize("rid", OPEN)
def test_checkout_state_machine(user, rid):
    a, b = MENUS[rid][:2]
    call = user(city=VENUES[rid]["city"], diet="nonveg", budget=a["price"])
    call("add_to_cart", dish_id=a["id"])
    old = call("preview_order")
    assert not old["over_budget"]
    call("add_to_cart", dish_id=b["id"])
    call(
        "place_order", 400, confirmation_id=old["confirmation_id"], approve_budget=True
    )
    p = call("preview_order")
    assert p["total"] == a["price"] + b["price"] and p["over_budget"]
    key = p["confirmation_id"]
    call("place_order", 400, confirmation_id=key)
    other = user(city=VENUES[rid]["city"])
    other("place_order", 400, confirmation_id=key, approve_budget=True)
    order = call("place_order", confirmation_id=key, approve_budget=True)
    assert order["items"] == p["items"] and order["total"] == p["total"]
    call("place_order", 400, confirmation_id=key, approve_budget=True)
    oid = order["order_id"]
    for op in ("track_order", "cancel_order"):
        other(op, 400, order_id=oid)
    assert call("cancel_order", order_id=oid)["status"] == "CANCELLED"
    call("cancel_order", 400, order_id=oid)
    assert call("track_order", order_id=oid)["status"] == "CANCELLED"
    assert not call("view_cart")["items"]


@pytest.mark.parametrize("city", CITIES)
@pytest.mark.parametrize("diet", DIETS)
@pytest.mark.parametrize(
    "text",
    [
        "something spicy under ₹300",
        "vegetarian dinner without dairy",
        "something mild within 30 minutes",
        "spicy under ₹300, no peanuts",
    ],
)
def test_conversation(user, city, diet, text):
    call = user(city=city, diet=diet, allergens=["peanut"])
    events = call("/api/chat", text=text)
    assert not any("could not process" in x.get("reply", "").lower() for x in events)
    state = call("/api/me")
    assert not state["orders"]
    cart = state["cart"]
    choices = [d for event in events for d in event.get("alternatives", [])]
    if cart["items"]:
        assert "preview_order" in [e.get("tool") for e in events]
        assert "yes" in events[-1]["reply"]
    else:
        assert choices or "No matching" in events[-1]["reply"]
    for x in cart["items"] + choices:
        d = DISHES[x["id"]]
        assert "peanut" not in d["allergens"]
        assert (
            diet == "nonveg"
            or d["veg_type"] == "veg"
            or (diet == "eggetarian" and d["veg_type"] == "egg")
        )
        if diet == "jain":
            assert d["jain_friendly"]
        if "dairy" in text:
            assert "dairy" not in d["allergens"] and d["veg_type"] == "veg"
        if "spicy" in text:
            assert d["price"] <= 300 and d["spice_level"] >= 4
        if "mild" in text:
            assert x["eta"] <= 30 and d["spice_level"] <= 2
    call("/api/chat", text="no")
    call("/api/chat", text="yes")
    assert not call("/api/me")["orders"]


@pytest.mark.parametrize("seed", range(36))
def test_cart_sequence(user, seed):
    rng = random.Random(seed)
    rid = OPEN[seed * 3]
    call = user(city=VENUES[rid]["city"], diet="nonveg")
    model = {}
    for _ in range(12):
        dish = rng.choice(MENUS[rid][:4])["id"]
        mode = rng.choice(["add", "set", "replace"])
        q = rng.choice([0, 1, 2, 50, 99, 100])
        value = q + (model.get(dish, 0) if mode == "add" else 0)
        valid = value <= 99 and (q > 0 or mode == "set")
        call("add_to_cart", 200 if valid else 400, dish_id=dish, mode=mode, quantity=q)
        if valid:
            if mode == "replace":
                model.clear()
            if value:
                model[dish] = value
            else:
                model.pop(dish, None)
        actual = call("view_cart")
        assert {x["id"]: x["quantity"] for x in actual["items"]} == model
        assert actual["total"] == sum(DISHES[k]["price"] * n for k, n in model.items())


@pytest.mark.parametrize(
    "path",
    [
        "/mcp",
        "/api/me",
        "/api/orders/events",
        "/api/chat",
        "/api/tools/view_cart",
        "/api/logout",
    ],
)
@pytest.mark.parametrize(
    "auth", ["", "Bearer ", "Basic invalid", "Bearer expired", "invalid"]
)
def test_session_required(request_api, path, auth):
    verb = "GET" if path in ("/api/me", "/api/orders/events") else "POST"
    assert request_api(verb, path, headers={"Authorization": auth}).status_code == 401


@pytest.mark.parametrize(
    "data",
    [{"budget": v} for v in (False, True, 0, -1, 1.5, None, "500")]
    + [
        {"diet": "vegan"},
        {"city": "unknown"},
        {"lat": 91},
        {"lng": -181},
        {"allergens": "peanut"},
    ],
)
def test_profile_validation(request_api, data):
    assert request_api("POST", "/api/eval/token", json=data).status_code == 422
