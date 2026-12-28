"""Exercise Twiggy's test-token contract and eight tools over a real HTTP connection."""

import argparse
import asyncio
from urllib.parse import urlsplit

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


async def verify(base):
    url = urlsplit(base)
    if url.scheme != "https" and not (
        url.scheme == "http" and url.hostname in {"localhost", "127.0.0.1", "::1"}
    ):
        raise ValueError("Use HTTPS outside localhost.")
    profile = {
        "city": "Bengaluru",
        "budget": 500,
        "diet": "veg",
        "allergens": ["peanut"],
    }
    async with httpx.AsyncClient(timeout=100) as http:
        assert (await http.post(base + "/mcp")).status_code == 401
        response = await http.post(base + "/api/eval/token", json=profile)
        response.raise_for_status()
        http.headers["Authorization"] = "Bearer " + response.json()["token"]
        async with (
            streamable_http_client(base + "/mcp", http_client=http) as (read, write, _),
            ClientSession(read, write) as client,
        ):
            await client.initialize()
            tools = (await client.list_tools()).tools
            required = {
                "search_restaurants",
                "get_menu",
                "view_cart",
                "add_to_cart",
                "preview_order",
                "place_order",
                "track_order",
                "cancel_order",
            }
            assert {
                t.name for t in tools if t.inputSchema and t.outputSchema
            } >= required

            async def call(name, **args):
                result = await client.call_tool(name, args)
                if result.isError or result.structuredContent is None:
                    raise RuntimeError(f"{name} failed")
                return result.structuredContent

            venues = (await call("search_restaurants", max_price=300, max_eta=30))[
                "restaurants"
            ]
            assert venues
            venue = venues[0]
            x = venue["matches"][0]
            assert x["veg_type"] == "veg" and "peanut" not in x["allergens"]
            assert x["eta"] <= 30 and x["price"] <= 300
            menu = (await call("get_menu", restaurant_id=venue["id"]))["dishes"]
            assert x in menu
            await call("add_to_cart", dish_id=x["id"])
            cart = await call("view_cart")
            assert cart["total"] == x["price"]
            assert (await client.call_tool("place_order", {})).isError
            preview = await call("preview_order")
            assert preview["items"] == cart["items"] and preview["total"] == x["price"]
            # Simulated approval in a fresh competition test account.
            order = await call(
                "place_order", confirmation_id=preview["confirmation_id"]
            )
            key = {"order_id": order["order_id"]}
            assert (await call("track_order", **key))["items"] == cart["items"]
            assert (await call("cancel_order", **key))["status"] == "CANCELLED"
            assert (
                await client.call_tool(
                    "place_order", {"confirmation_id": preview["confirmation_id"]}
                )
            ).isError
        (await http.post(base + "/api/logout")).raise_for_status()
        assert (await http.post(base + "/mcp")).status_code == 401
    print("PASS: test token, eight tools, confirmation checks and cancellation")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", nargs="?", default="http://127.0.0.1:8000")
    asyncio.run(verify(parser.parse_args().base.rstrip("/")))
