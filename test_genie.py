import asyncio, os, httpx

os.environ["GENIE_DB"] = ":memory:"
from server import app, dishes, restaurants
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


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
