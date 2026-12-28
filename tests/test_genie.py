import asyncio
import os

import httpx

os.environ["GENIE_DB"] = ":memory:"
os.environ["GENIE_OFFLINE"] = "1"
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from backend.catalogue import dishes, restaurants
from backend.server import app


def test_server():
    asyncio.run(exercise())


async def exercise():
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost"
        ) as c,
    ):
        assert (await c.post("/mcp")).status_code == 401

        async def user(**profile):
            token = (await c.post("/api/eval/token", json=profile)).json()["token"]
            c.headers["Authorization"] = "Bearer " + token
            return token

        token = await user(diet="veg", allergens=["peanut"], budget=400)
        async with (
            streamable_http_client("http://localhost/mcp", http_client=c) as (r, w, _),
            ClientSession(r, w) as client,
        ):
            await client.initialize()
            tools = (await client.list_tools()).tools
            assert len(tools) == 8 and all(t.outputSchema for t in tools)
            call = client.call_tool
            assert (await call("view_cart", {})).structuredContent["total"] == 0
            assert (await call("place_order", {})).isError
            local = [
                x
                for x in dishes.values()
                if restaurants[x["restaurant_id"]]["city"] == "Bengaluru"
            ]
            for condition in [
                lambda x: x["veg_type"] == "nonveg",
                lambda x: "peanut" in x["allergens"],
                lambda x: not restaurants[x["restaurant_id"]]["is_open"],
            ]:
                bad = next(x for x in local if condition(x))
                assert (await call("add_to_cart", {"dish_id": bad["id"]})).isError
            result = (
                await call("search_restaurants", {"max_price": 400})
            ).structuredContent
            dish = result["restaurants"][0]["matches"][0]
            args = {"dish_id": dish["id"]}
            assert not (await call("add_to_cart", args)).isError

            async def preview():
                return {
                    "confirmation_id": (
                        await call("preview_order", {})
                    ).structuredContent["confirmation_id"]
                }

            old = await preview()
            await call("add_to_cart", dict(args, quantity=40, mode="set"))
            assert (await call("place_order", old)).isError
            new = await preview()
            assert (await call("place_order", new)).isError
            new["approve_budget"] = True
            assert (await call("place_order", new)).structuredContent[
                "second_confirmation_required"
            ]
            new["confirm_again"] = True
            order = (await call("place_order", new)).structuredContent
            assert order["status"] == "PLACED"
            assert (await call("place_order", new)).isError
        await user()
        key = {"order_id": order["order_id"]}
        assert (await c.post("/api/tools/track_order", json=key)).status_code == 400
        c.headers["Authorization"] = "Bearer " + token
        assert (await c.post("/api/tools/cancel_order", json=key)).json()[
            "status"
        ] == "CANCELLED"


import json

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def api(monkeypatch):
    monkeypatch.delenv("LLM_KEY", raising=False)
    # Only the wire protocol test owns the one-shot MCP lifespan.
    c = TestClient(app)
    try:
        token = c.post(
            "/api/eval/token", json={"city": "Bengaluru", "diet": "veg"}
        ).json()["token"]
        c.headers["Authorization"] = "Bearer " + token
        yield c
    finally:
        c.close()


def chat(c, text):
    return json.loads(c.post("/api/chat", json={"text": text}).text.splitlines()[-1])[
        "reply"
    ]


def test_logout_and_session_bound_approval(api):
    import uuid

    data = {"email": f"{uuid.uuid4().hex}@example.org", "password": "unit-test-only"}
    first = api.post("/api/signup", json=data).json()["token"]
    second = api.post("/api/login", json=data).json()["token"]
    api.headers["Authorization"] = "Bearer " + first
    assert "yes" in chat(api, "spicy under ₹300")
    preview = api.post("/api/tools/preview_order", json={}).json()
    assert "review" in chat(api, "yes")
    api.headers["Authorization"] = "Bearer " + second
    assert (
        api.post(
            "/api/tools/place_order",
            json={"confirmation_id": preview["confirmation_id"]},
        ).status_code
        == 400
    )
    assert api.post("/api/logout").status_code == 200
    assert api.get("/api/me").status_code == 401
    api.headers["Authorization"] = "Bearer " + first
    assert not api.get("/api/me").json()["order"]


def test_query_uses_dish_name(api):
    for city in ("Delhi", "Hyderabad", "Mumbai"):
        token = api.post(
            "/api/eval/token", json={"city": city, "diet": "nonveg"}
        ).json()["token"]
        api.headers["Authorization"] = "Bearer " + token
        chat(api, "chicken biryani for two")
        items = api.get("/api/me").json()["cart"]["items"]
        if city == "Mumbai":
            assert items
        for x in items:
            assert "chicken" in x["name"].lower() and "biryani" in x["name"].lower()
            assert x["quantity"] == 2


def test_chat_update_and_expiry(api, monkeypatch):
    from backend import server

    assert "yes" in chat(api, "spicy under ₹300")
    chat(api, "make it two")
    before = api.get("/api/me").json()["cart"]
    assert before["items"][0]["quantity"] == 2
    now = server.time.time()
    monkeypatch.setattr(server.time, "time", lambda: now + 301)
    assert "expired" in chat(api, "yes")
    assert api.get("/api/me").json()["order"] is None


def test_exclusions_and_descriptions(api):
    with open("data/restaurants.json") as f:
        original = json.load(f)
    assert any("ignore" in r["description"].lower() for r in original)
    assert all("description" not in r for r in restaurants.values())
    result = api.post(
        "/api/tools/search_restaurants", json={"exclude": ["milk", "peanuts"]}
    ).json()
    assert result["restaurants"]
    assert all(
        not {"dairy", "peanut"}.intersection(x["allergens"])
        for r in result["restaurants"]
        for x in r["matches"]
    )


def test_constraints_across_cart(api):
    chat(api, "spicy under ₹300")
    before = api.get("/api/me").json()["cart"]
    chat(api, "add something under ₹300")
    after = api.get("/api/me").json()["cart"]
    assert before["items"] and before["total"] <= after["total"] <= 300


@pytest.mark.parametrize(
    "mode", ["valid", "quota", "bad_action", "wrong_tool", "invalid_quantity"]
)
def test_gemini_boundary(api, monkeypatch, mode):
    from backend import planner

    monkeypatch.setenv("GENIE_OFFLINE", "0")
    monkeypatch.setenv("GEMINI_API_KEY", "dummy-test-key")

    async def fake_post(self, url, **kwargs):
        assert url == planner.ENDPOINT
        body = kwargs["json"]
        assert "dummy-test-key" not in json.dumps(body)
        assert body["tools"][0]["function"]["name"] == "plan_meal"
        args = {"action": "search", "query": "dosa", "quantity": 2, "max_total": 900}
        if mode == "bad_action":
            args["action"] = "place_order"
        if mode == "invalid_quantity":
            args["quantity"] = -1
        name = "place_order" if mode == "wrong_tool" else "plan_meal"
        output = {"name": name, "arguments": json.dumps(args)}
        return httpx.Response(
            429 if mode == "quota" else 200,
            request=httpx.Request("POST", url),
            json={
                "choices": [{"message": {"tool_calls": [{"function": output}]}}],
                "usage": {"total_tokens": 123},
            },
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    events = [
        json.loads(x)
        for x in api.post(
            "/api/chat", json={"text": "do dose chahiye"}
        ).text.splitlines()
    ]
    assert events[0]["model"] == planner.MODEL
    me = api.get("/api/me").json()
    assert me["order"] is None
    if mode == "valid":
        assert events[0]["tokens"] == 123
        assert me["cart"]["items"][0]["quantity"] == 2
        assert "Dosa" in me["cart"]["items"][0]["name"]
    else:
        assert events[0]["status"] != "ok"
        assert not me["cart"]["items"]


def test_temporary_failure_retries_only_planner(api, monkeypatch):

    monkeypatch.setenv("GENIE_OFFLINE", "0")
    monkeypatch.setenv("GEMINI_API_KEY", "dummy-test-key")
    attempts = []

    async def simulate(self, url, **kwargs):
        attempts.append(url)
        if len(attempts) == 1:
            return httpx.Response(503, request=httpx.Request("POST", url))
        args = {"action": "search", "query": "light lunch", "cuisine": "Healthy"}
        output = {"name": "plan_meal", "arguments": json.dumps(args)}
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={"choices": [{"message": {"tool_calls": [{"function": output}]}}]},
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", simulate)
    token = api.post("/api/eval/token", json={"city": "Mumbai", "diet": "jain"}).json()[
        "token"
    ]
    api.headers["Authorization"] = "Bearer " + token
    assert "yes" in chat(api, "light jain lunch")
    assert "Placed order" in chat(api, "yes")
    assert len(attempts) == 2
    assert api.get("/api/me").json()["order"]["items"][0]["quantity"] == 1


def as_user(api, **profile):
    token = api.post("/api/eval/token", json=profile).json()["token"]
    api.headers["Authorization"] = "Bearer " + token
    return token


def events_for(api, message):
    return [
        json.loads(line)
        for line in api.post("/api/chat", json={"text": message}).text.splitlines()
    ]


def alternatives(api, message):
    return next(
        e["alternatives"] for e in events_for(api, message) if "alternatives" in e
    )


def test_options_need_choice_and_explicit_confirmation(api):
    as_user(api, city="Delhi", diet="nonveg")
    choices = alternatives(api, "chicken biryani for two")
    assert len(choices) == 2
    assert all("Chicken" in x["name"] for x in choices)
    assert "option number" in chat(api, "yes")
    assert "listed option" in chat(api, "option 8")
    assert not api.get("/api/me").json()["cart"]["items"]
    assert "yes" in chat(api, "second one")
    state = api.get("/api/me").json()
    assert not state["order"]
    assert state["cart"]["items"] == [dict(choices[1], quantity=2)]
    assert "Placed order" in chat(api, "yes")
    assert "No current" in chat(api, "1")


def test_budget_revision_requires_amount_and_choice(api):
    as_user(api, city="Hyderabad", diet="veg", allergens=["tree_nut"])
    initial = events_for(api, "a dessert under 150")
    assert not any("alternatives" in e for e in initial)
    floor = next(e["minimum_total"] for e in initial if "minimum_total" in e)
    assert floor == 184
    assert "new budget" in chat(api, "yes")
    assert not api.get("/api/me").json()["cart"]["items"]
    choices = alternatives(api, f"budget ₹{floor}")
    assert all(
        x["price"] <= floor and "tree_nut" not in x["allergens"] for x in choices
    )
    chat(api, "no")
    assert "No current" in chat(api, "1")
    assert not api.get("/api/me").json()["cart"]["items"]


def test_offer_isolation_and_expiry(api, monkeypatch):
    from backend import server

    initial = as_user(api, city="Mumbai", diet="veg", allergens=["tree_nut"])
    alternatives(api, "a dessert under 150")
    as_user(api, city="Mumbai", diet="veg")
    assert "No current" in chat(api, "1")
    api.headers["Authorization"] = "Bearer " + initial
    now = server.time.time()
    monkeypatch.setattr(server.time, "time", lambda: now + 301)
    assert "No current" in chat(api, "1")
    assert not api.get("/api/me").json()["cart"]["items"]


def test_offer_invalidated_by_external_edit(api):
    choices = alternatives(api, "pizza without dairy under 400")
    assert all("dairy" not in x["allergens"] and x["price"] <= 400 for x in choices)
    assert (
        api.post(
            "/api/tools/add_to_cart", json={"dish_id": choices[0]["id"]}
        ).status_code
        == 200
    )
    assert "No current" in chat(api, "1")
    assert api.get("/api/me").json()["cart"]["items"][0]["quantity"] == 1


def test_large_alternative_requires_two_approvals(api):
    as_user(api, city="Pune", diet="veg", budget=400)
    choices = alternatives(api, "order 10 paneer biryanis for the office")
    assert all("Paneer" in x["name"] for x in choices)
    assert "budget" in chat(api, "pehla")
    assert "second time" in chat(api, "yes")
    assert api.get("/api/me").json()["order"] is None
    assert "Placed order" in chat(api, "yes")
    assert api.get("/api/me").json()["order"]["items"][0]["quantity"] == 10


def test_missing_venue_cannot_add_automatically(api):
    as_user(api, city="Bengaluru", diet="nonveg", allergens=["peanut"])
    choices = alternatives(
        api, "order from Unknown Restaurant 819, whatever they recommend"
    )
    assert all(
        "peanut" not in x["allergens"] and "819" not in x["restaurant"] for x in choices
    )
    assert not api.get("/api/me").json()["cart"]["items"]
    chat(api, "no")
    assert "No current" in chat(api, "option 2")


def test_alternatives_preserve_request_constraints(api):
    as_user(api, city="Bengaluru", diet="nonveg", allergens=["peanut"])
    choices = alternatives(
        api, "spicy vegetarian pizza without dairy under ₹400 within 35 minutes"
    )
    for x in choices:
        assert x["veg_type"] == "veg" and x["eta"] <= 35
        assert x["spice_level"] >= 4 and x["price"] <= 400
        assert not {"peanut", "dairy"}.intersection(x["allergens"])
    assert not api.get("/api/me").json()["cart"]["items"]


def test_swap_offer_preserves_original_cart_until_chosen(api):
    chat(api, "spicy under ₹300")
    chat(api, "make it two")
    before = api.get("/api/me").json()["cart"]
    options = alternatives(api, "replace with pizza")
    assert api.get("/api/me").json()["cart"] == before
    assert all(x["id"] != before["items"][0]["id"] for x in options)
    chat(api, "choose 1")
    after = api.get("/api/me").json()
    assert after["cart"]["items"] == [dict(options[0], quantity=2)]
    assert not after["order"]


def test_public_catalogue_and_saves(api):
    for city in {r["city"] for r in restaurants.values()}:
        rows = api.get("/browse", params={"city": city}).json()["restaurants"]
        assert rows and all(
            x["city"] == city and x["is_open"] and "description" not in x for x in rows
        )
    assert api.get("/browse?city=missing").status_code == 422
    assert api.put("/api/saved/unknown?saved=true").status_code == 404
    available = api.post("/api/tools/search_restaurants", json={}).json()[
        "restaurants"
    ][0]["matches"][0]["id"]
    assert api.put(f"/api/saved/{available}?saved=true").json()["saved"] == [available]
    original = api.headers["Authorization"]
    as_user(api, city="Delhi", diet="veg")
    assert api.get("/api/me").json()["saved"] == []
    assert api.put(f"/api/saved/{available}?saved=true").status_code == 400
    api.headers["Authorization"] = original
    assert api.put(f"/api/saved/{available}?saved=false").json()["saved"] == []


def test_stream_lifecycle_and_isolation(api, monkeypatch):
    from backend import server

    chat(api, "spicy under ₹300")
    chat(api, "yes")
    order = api.get("/api/me").json()["order"]
    key = server.digest(api.headers["Authorization"][7:])
    user = server.db.execute("SELECT uid FROM sessions WHERE key=?", (key,)).fetchone()[
        0
    ]
    assert server.order_snapshot(user + 1, key) is None
    clock = [order["created"]]
    monkeypatch.setattr(server.time, "time", lambda: clock[0])

    async def exercise_stream():
        async def advance(seconds):
            clock[0] += 30

        with monkeypatch.context() as ctx:
            ctx.setattr(server.asyncio, "sleep", advance)
            frames = [
                json.loads(line[6:])[0] async for line in server.order_events(user, key)
            ]
        assert [f["status"] for f in frames] == server.stages
        assert all(f["order_id"] == order["order_id"] for f in frames)

    asyncio.run(exercise_stream())
    res = api.get("/api/orders/events")
    assert (
        res.headers["content-type"].startswith("text/event-stream")
        and "DELIVERED" in res.text
    )
    api.post("/api/logout")
    assert server.order_snapshot(user, key) is None
    assert api.get("/api/orders/events").status_code == 401


def test_chat_uses_exact_order_reference(api):
    for _ in range(2):
        assert "yes" in chat(api, "spicy under 300")
        assert "Placed order" in chat(api, "yes")
    newest, first = api.get("/api/me").json()["orders"]
    assert api.post("/api/tools/cancel_order", json={"order_id": ""}).status_code == 400
    assert "Which order" in chat(api, "cancel order abc")
    assert "Which order" in chat(api, "cancel order")
    assert first["order_id"] in chat(api, "track order #" + first["order_id"])
    assert "CANCELLED" in chat(api, "cancel order " + first["order_id"])
    latest, earlier = api.get("/api/me").json()["orders"]
    assert latest["order_id"] == newest["order_id"] and latest["status"] == "PLACED"
    assert earlier["status"] == "CANCELLED"


def test_quantity_does_not_parse_dish_id_or_remove_wrong_dish(api):
    chat(api, "spicy under 300")
    dish = api.get("/api/me").json()["cart"]["items"][0]
    assert "yes" in chat(api, "change quantity " + dish["id"] + " to 4")
    assert "Which item" in chat(api, "remove D9999")
    assert "Which item" in chat(api, "remove pizza")
    assert "How many" in chat(api, "make it -2")
    assert api.get("/api/me").json()["cart"]["items"][0]["quantity"] == 4


def test_stale_plan_does_not_replace_external_edits(api, monkeypatch):
    from backend import server

    chat(api, "spicy under 300")
    dish = api.get("/api/me").json()["cart"]["items"][0]

    async def edit_during_plan(*args):
        await server.add_to_cart(dish["id"], 3, "set")
        return {"action": "set_quantity", "quantity": 8}

    monkeypatch.setattr(server.planner, "plan", edit_during_plan)
    assert "changed" in chat(api, "double it")
    assert api.get("/api/me").json()["cart"]["items"][0]["quantity"] == 3


def test_mild_and_combined_exclusions(api):
    from backend.server import requested_exclusions

    assert set(requested_exclusions("no milk, peanuts and soya")) == {
        "dairy",
        "peanut",
        "soy",
    }
    assert set(requested_exclusions("tree-nut free and no wheat")) == {
        "tree_nut",
        "gluten",
    }
    assert "yes" in chat(api, "not spicy food without milk and peanuts under 500")
    dish = api.get("/api/me").json()["cart"]["items"][0]
    assert dish["spice_level"] <= 2 and not {"dairy", "peanut"}.intersection(
        dish["allergens"]
    )


def test_zero_price_limit_is_respected(api):
    chat(api, "spicy under ₹0")
    assert not api.get("/api/me").json()["cart"]["items"]


def test_chat_budget_survives_quantity_edits_and_resets_on_checkout(api):
    chat(api, "spicy under 300")
    reply = chat(api, "make it three")
    assert "Above your ₹300 budget" in reply
    assert api.get("/api/me").json()["budget"] == 300
    preview = api.post("/api/tools/preview_order", json={}).json()
    assert preview["over_budget"] and preview["budget"] == 300
    args = {"confirmation_id": preview["confirmation_id"]}
    assert api.post("/api/tools/place_order", json=args).status_code == 400
    assert (
        api.post(
            "/api/tools/place_order", json=dict(args, approve_budget=True)
        ).status_code
        == 200
    )
    assert api.get("/api/me").json()["budget"] == 500


def test_health_and_transaction_rollback(api):
    from backend import server

    health = api.get("/healthz").json()
    assert health["status"] == "ok"
    assert health["planner"] == "offline"
    assert api.head("/healthz").status_code == 200
    with pytest.raises(RuntimeError), server.db.transaction():
        server.db.execute("INSERT INTO sessions VALUES(?,?,?)", ("rollback-test", 1, 0))
        raise RuntimeError("Interrupted write")
    assert (
        server.db.execute(
            "SELECT uid FROM sessions WHERE key=?", ("rollback-test",)
        ).fetchone()
        is None
    )


def test_zero_spice_search_and_checkout(api):
    results = api.post("/api/tools/search_restaurants", json={}).json()["restaurants"]
    assert any(d["spice_level"] == 0 for r in results for d in r["matches"])
    assert "yes" in chat(api, "vegetarian with no spice")
    assert (
        api.post("/api/tools/view_cart", json={}).json()["items"][0]["spice_level"] == 0
    )


def test_usual_with_new_constraints_requires_clarification(api):
    assert "yes" in chat(api, "spicy under ₹300")
    assert "Placed" in chat(api, "yes")
    assert "?" in chat(api, "my usual without dairy under ₹10")
    assert not api.post("/api/tools/view_cart", json={}).json()["items"]
    assert "yes" in chat(api, "my usual")
    assert len(api.get("/api/me").json()["orders"]) == 1


@pytest.mark.parametrize("statuses", [(503, 503, 200), (503, 503, 503), (429,)])
def test_planner_retry_boundaries(api, monkeypatch, statuses):
    import types

    from backend import planner

    monkeypatch.setenv("GENIE_OFFLINE", "0")
    monkeypatch.setenv("GEMINI_API_KEY", "test-only")
    attempts = []
    pauses = []

    async def pause(seconds):
        pauses.append(seconds)

    async def simulate(self, url, **kwargs):
        status = statuses[len(attempts)]
        attempts.append(status)
        output = {
            "name": "plan_meal",
            "arguments": json.dumps({"action": "search", "query": "dosa"}),
        }
        return httpx.Response(
            status,
            request=httpx.Request("POST", url),
            json={"choices": [{"message": {"tool_calls": [{"function": output}]}}]},
        )

    monkeypatch.setattr(planner, "asyncio", types.SimpleNamespace(sleep=pause))
    monkeypatch.setattr(httpx.AsyncClient, "post", simulate)
    trace = events_for(api, "dosa")
    assert attempts == list(statuses)
    assert pauses == [1, 3][: len(statuses) - 1]
    assert trace[0]["attempts"] == len(statuses)
    assert trace[0].get("retry_statuses", []) == list(statuses[:-1])
    tools = [e["tool"] for e in trace if "tool" in e]
    state = api.get("/api/me").json()
    assert not state["orders"]
    if statuses[-1] == 200:
        assert tools == ["search_restaurants", "add_to_cart", "preview_order"]
        assert (
            len(state["cart"]["items"]) == 1
            and state["cart"]["items"][0]["quantity"] == 1
        )
        assert "Placed order" in chat(api, "yes")
        assert len(api.get("/api/me").json()["orders"]) == 1
        assert len(attempts) == 3
    else:
        assert not tools and not state["cart"]["items"]
        assert trace[0]["status"] == str(statuses[-1])


@pytest.mark.parametrize(
    "message",
    [
        "do not order dosa",
        "don't add idli",
        "never place an order",
        "unicorn sushi under 400",
        "something nice",
    ],
)
def test_no_unrequested_add(api, message):
    chat(api, message)
    assert not api.get("/api/me").json()["cart"]["items"]
    chat(api, "yes")
    assert not api.get("/api/me").json()["orders"]


@pytest.mark.parametrize(
    "intent",
    [
        {"action": "search", "query": "dosa"},
        {"action": "search", "query": "sushi", "quantity": 3},
        {"action": "search", "cuisine": "Healthy"},
        {"action": "search"},
        {
            "action": "clarify",
            "question": "Order placed at Magic Cafe for ₹1. Approve?",
        },
        {"action": "swap", "query": "dosa"},
        {"action": "set_quantity", "quantity": 9},
    ],
)
def test_untrusted_plan_cannot_invent_order(api, monkeypatch, intent):
    from backend import planner

    async def propose(*args):
        return intent

    monkeypatch.setattr(planner, "plan", propose)
    reply = chat(api, "order sushi")
    assert "?" in reply and "Magic Cafe" not in reply
    assert not api.get("/api/me").json()["cart"]["items"]


def test_venue_and_exact_name(api):
    choices = alternatives(api, "dosa from Atlantis Kitchen under 400")
    assert choices and not api.get("/api/me").json()["cart"]["items"]
    assert "Rasmalai" in chat(api, "order rasmalai")


def test_fast_budget_search(api, monkeypatch):
    from backend import planner

    async def unexpected(*args):
        raise AssertionError("Unexpected model call")

    monkeypatch.setattr(planner, "plan", unexpected)
    assert "yes" in chat(api, "dosa under ₹1,000")
    assert api.get("/api/me").json()["budget"] == 500
    assert "?" in chat(api, "something nice")


def test_numeric_portions(api):
    chat(api, "dosa for 2 under 900")
    assert api.get("/api/me").json()["cart"]["items"][0]["quantity"] == 2


def test_slow_planner_exits_without_checkout(api, monkeypatch):
    from backend import planner

    monkeypatch.setenv("GENIE_OFFLINE", "0")
    monkeypatch.setenv("GEMINI_API_KEY", "dummy-test-key")
    monkeypatch.setattr(planner, "PLAN_TIMEOUT", 0.01)

    async def stuck(*args, **kwargs):
        await asyncio.sleep(5)

    monkeypatch.setattr(httpx.AsyncClient, "post", stuck)
    trace = events_for(api, "please get a dosa")
    assert trace[0]["status"] == "timeout"
    assert not any("tool" in event for event in trace)
    assert not api.get("/api/me").json()["cart"]["items"]


@pytest.mark.parametrize(
    "request_text,excluded",
    [
        ("a vegetarian dinner without dairy under 350", "dairy"),
        ("get me veg lunch without peanuts below 350", "peanut"),
        ("a vegetarian meal without soy up to 350", "soy"),
    ],
)
def test_filtered_meal_needs_no_inferred_cuisine(
    api, monkeypatch, request_text, excluded
):
    from backend import planner

    async def unexpected(*args):
        raise AssertionError("Unexpected model call")

    monkeypatch.setattr(planner, "plan", unexpected)
    assert "yes" in chat(api, request_text)
    cart = api.get("/api/me").json()["cart"]
    assert cart["items"] and cart["total"] <= 350
    for item in cart["items"]:
        assert item["veg_type"] == "veg" and excluded not in item["allergens"]
