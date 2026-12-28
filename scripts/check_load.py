"""Bounded loopback-only reliability check. Never targets a remote deployment."""

import asyncio
import json
import os
import socket
import statistics
import time

import httpx
import uvicorn

USERS = 20
ROUNDS = 10


async def exercise(port):
    durations = []
    async with httpx.AsyncClient(
        base_url=f"http://127.0.0.1:{port}", timeout=30, trust_env=False
    ) as client:

        async def request(method, path, token=None, expected=(200,), **data):
            headers = {"Authorization": "Bearer " + token} if token else {}
            start = time.perf_counter()
            r = await client.request(
                method, path, headers=headers, json=data if method == "POST" else None
            )
            durations.append((time.perf_counter() - start) * 1000)
            assert r.status_code in expected, (path, r.status_code)
            return r

        async def customer(index):
            token = (await request("POST", "/api/eval/token")).json()["token"]
            for step in range(ROUNDS):
                qty = 1 + (index + step) % USERS
                await request(
                    "POST",
                    "/api/tools/add_to_cart",
                    token,
                    dish_id="D0013",
                    mode="set",
                    quantity=qty,
                )
                state = (await request("GET", "/api/me", token)).json()
                assert state["cart"]["total"] == 286 * qty
                assert not state["orders"]
                review = (
                    await request("POST", "/api/tools/preview_order", token)
                ).json()
                assert review["items"] == state["cart"]["items"]
            await request("POST", "/api/logout", token)
            await request("GET", "/api/me", token, expected=(401,))

        start = time.perf_counter()
        await asyncio.gather(*(customer(i) for i in range(USERS)))
        token = (await request("POST", "/api/eval/token")).json()["token"]
        await request("POST", "/api/tools/add_to_cart", token, dish_id="D0013")
        preview = (await request("POST", "/api/tools/preview_order", token)).json()
        attempts = await asyncio.gather(
            *(
                request(
                    "POST",
                    "/api/tools/place_order",
                    token,
                    expected=(200, 400),
                    confirmation_id=preview["confirmation_id"],
                )
                for _ in range(USERS)
            )
        )
        assert sum(r.status_code == 200 for r in attempts) == 1
        assert len((await request("GET", "/api/me", token)).json()["orders"]) == 1
        print(
            json.dumps(
                {
                    "simultaneous_users": USERS,
                    "requests": len(durations),
                    "unexpected_responses": 0,
                    "seconds": round(time.perf_counter() - start, 2),
                    "p95_ms": round(
                        statistics.quantiles(durations, n=100, method="inclusive")[94],
                        2,
                    ),
                    "duplicate_orders": 0,
                }
            )
        )


async def main():
    os.environ.update(
        GENIE_DB=":memory:", GENIE_OFFLINE="1", RENDER_EXTERNAL_HOSTNAME=""
    )
    from backend import server
    from backend.server import app

    assert not server.db.url and not server.planner.enabled()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        service = uvicorn.Server(
            uvicorn.Config(app, log_level="warning", access_log=False)
        )
        task = asyncio.create_task(service.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(20):
                while not service.started:
                    if task.done():
                        await task
                        raise RuntimeError("Local service failed to start")
                    await asyncio.sleep(0.05)
            await exercise(port)
        finally:
            service.should_exit = True
            await task


if __name__ == "__main__":
    asyncio.run(main())
