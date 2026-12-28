"""Competition contract tests using only synthetic users and the supplied dataset."""

import asyncio
import json
import os
from pathlib import Path

import httpx
import pytest

os.environ["GENIE_DB"] = ":memory:"
os.environ["GENIE_OFFLINE"] = "1"

from fastapi.testclient import TestClient

from backend import server
from backend.catalogue import dishes, restaurants, safe


def login(c, **profile):
    res = c.post("/api/eval/token", json=profile)
    assert res.status_code == 200
    c.headers["Authorization"] = "Bearer " + res.json()["token"]


@pytest.fixture
def client():
    c = TestClient(server.app)
    login(c)
    yield c
    c.close()


def call(c, name, **data):
    return c.post("/api/tools/" + name, json=data)


def chat(c, text):
    return json.loads(c.post("/api/chat", json={"text": text}).text.splitlines()[-1])[
        "reply"
    ]


def me(c):
    return c.get("/api/me").json()


@pytest.mark.parametrize("diet", ["veg", "jain", "nonveg", "eggetarian"])
def test_complete_catalogue(diet):
    raw = json.loads(Path("data/dishes.json").read_text(encoding="utf8"))
    assert len(raw) == len(dishes) == 3000
    for blocked in (
        [],
        *[
            [a]
            for a in (
                "peanut",
                "tree_nut",
                "gluten",
                "egg",
                "soy",
                "shellfish",
                "dairy",
            )
        ],
        ["peanut", "dairy", "egg"],
    ):
        avoid = set(blocked)
        if "tree_nut" in avoid:
            avoid.add("peanut")
        for d in raw:
            allowed = (
                d["veg_type"] == "veg"
                or diet == "nonveg"
                or (diet == "eggetarian" and d["veg_type"] == "egg")
            )
            expected = (
                allowed
                and (diet != "jain" or d["jain_friendly"])
                and avoid.isdisjoint(d["allergens"])
            )
            assert (
                safe(dishes[d["id"]], {"diet": diet, "allergens": blocked}) == expected
            )


@pytest.mark.parametrize("city", server.cities)
@pytest.mark.parametrize("diet", ["veg", "jain", "nonveg", "eggetarian"])
def test_filtered_search(client, city, diet):
    login(client, city=city, diet=diet, allergens=["peanut"])
    rows = call(
        client, "search_restaurants", max_eta=40, max_price=350, min_rating=3.5
    ).json()["restaurants"]
    assert rows
    for r in rows:
        assert r["city"] == city and r["is_open"] and r["rating"] >= 3.5
        assert "description" not in r
        for x in r["matches"]:
            assert x["price"] <= 350 and x["prep_minutes"] <= x["eta"] <= 40
            assert "peanut" not in x["allergens"]
            assert (
                diet == "nonveg"
                or x["veg_type"] == "veg"
                or (diet == "eggetarian" and x["veg_type"] == "egg")
            )
            assert diet != "jain" or x["jain_friendly"]


def test_every_closed_restaurant(client):
    closed = [r for r in restaurants.values() if not r["is_open"]]
    assert closed
    for r in closed:
        login(client, city=r["city"], diet="nonveg")
        d = next(x for x in dishes.values() if x["restaurant_id"] == r["id"])
        assert call(client, "add_to_cart", dish_id=d["id"]).status_code == 400
        assert not me(client)["cart"]["items"]


@pytest.mark.parametrize("qty", [True, False, 1.5, "2", -1, 100, 0, None])
def test_invalid_quantities(client, qty):
    assert call(client, "add_to_cart", dish_id="D0013", quantity=qty).status_code == 400
    assert me(client)["cart"]["total"] == 0


@pytest.mark.parametrize("qty", [20, 21])
def test_second_approval_boundary(client, qty):
    login(client, city="Pune", budget=2000)
    assert call(client, "add_to_cart", dish_id="D0558", quantity=qty).is_success
    p = call(client, "preview_order").json()
    assert p["total"] == qty * 100
    assert p["extra_confirmation"] == (qty > 20)
    args = {"confirmation_id": p["confirmation_id"]}
    for bad in ["yes", 1, "true"]:
        assert (
            call(client, "place_order", **args, approve_budget=bad).status_code == 400
        )
    if qty > 20:
        assert call(client, "place_order", **args).status_code == 400
        args.update(approve_budget=True, confirm_again=True)
        assert call(client, "place_order", **args).json()[
            "second_confirmation_required"
        ]
        assert not me(client)["orders"]
    assert call(client, "place_order", **args).is_success
    assert call(client, "place_order", **args).status_code == 400
    assert len(me(client)["orders"]) == 1


def test_swap_retains_limit_and_restrictions(client):
    login(client, diet="nonveg")
    chat(client, "spicy vegetarian under ₹300 within 40 minutes without dairy")
    before = me(client)["cart"]["items"][0]
    chat(client, "swap it for something less spicy")
    s = me(client)
    x = s["cart"]["items"][0]
    assert x["spice_level"] < before["spice_level"]
    assert s["budget"] == 300 and x["price"] <= 300 and x["eta"] <= 40
    assert x["veg_type"] == "veg" and "dairy" not in x["allergens"]
    chat(client, "make it two")
    assert me(client)["budget"] == 300
    chat(client, "remove it")
    assert me(client)["budget"] == 500


def test_simultaneous_approval(client):
    call(client, "add_to_cart", dish_id="D0013").raise_for_status()
    token = call(client, "preview_order").json()["confirmation_id"]

    async def race():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=server.app),
            base_url="http://localhost",
            headers={"Authorization": client.headers["Authorization"]},
        ) as c:
            return await asyncio.gather(
                *(
                    c.post("/api/tools/place_order", json={"confirmation_id": token})
                    for _ in range(10)
                )
            )

    results = asyncio.run(race())
    assert sorted(r.status_code for r in results) == [200] + [400] * 9
    assert len(me(client)["orders"]) == 1


def test_exact_expiry_and_revocation(client, monkeypatch):
    clock = [1700000000.0]
    monkeypatch.setattr(server.time, "time", lambda: clock[0])
    login(client)
    call(client, "add_to_cart", dish_id="D0013").raise_for_status()
    token = call(client, "preview_order").json()["confirmation_id"]
    clock[0] += 300
    assert call(client, "place_order", confirmation_id=token).status_code == 400
    assert not me(client)["orders"]
    clock[0] += 86400 - 300
    for path in ("/api/me", "/api/orders/events", "/mcp"):
        assert client.get(path).status_code == 401
