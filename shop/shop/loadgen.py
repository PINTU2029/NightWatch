"""Steady synthetic traffic. Runs in its own process so a blocked shop cannot hide its own latency."""
import asyncio
import random
import time

import httpx

from . import settings as S

CLIENTS = [f"{k}-{i}" for k in ("web", "ios", "android") for i in range(1, 15)]
WORDS = ["wireless", "cotton", "steel", "bamboo lamp", "leather", "ceramic mug", "solar", "vintage"]


async def one(http: httpx.AsyncClient, client: str, route: str | None = None) -> None:
    r = random.random()
    h = {"x-client-id": client}
    try:
        if route == "search" or (route is None and r < 0.15):
            await http.get("/search", params={"q": random.choice(WORDS)}, headers=h)
        elif r < 0.45:
            await http.get("/orders", params={"customer_id": random.randint(1, 5000)}, headers=h)
        elif r < 0.75:
            await http.get(f"/products/{random.randint(1, 60000)}", headers=h)
        else:
            await http.post("/checkout", headers=h, json={
                "customer_id": random.randint(1, 5000), "product_id": random.randint(1, 60000),
                "qty": random.choices([1, 2, 3], [6, 3, 1])[0],
                "coupon": random.choice([None, None, "WELCOME10", "FESTIVE20", "DIWALI25"])})
    except httpx.HTTPError:
        pass


async def main() -> None:
    limits = httpx.Limits(max_connections=200)
    async with httpx.AsyncClient(base_url=S.SHOP_URL, timeout=6, limits=limits) as http:
        load = {"rps": S.BASE_RPS, "surge_client": None, "surge_rps": 0}
        tasks: set[asyncio.Task] = set()

        def fire(*a):
            if len(tasks) < 400:
                t = asyncio.create_task(one(http, *a))
                tasks.add(t)
                t.add_done_callback(tasks.discard)

        async def refresh():
            while True:
                try:
                    load.update((await http.get("/_ops/load", headers={"x-ops-token": S.OPS_TOKEN})).json())
                except (httpx.HTTPError, ValueError):
                    pass
                await asyncio.sleep(1.5)

        keep = asyncio.create_task(refresh())  # noqa: F841
        due = surge_due = time.monotonic()
        while True:
            now = time.monotonic()
            due, surge_due = max(due, now - 1), max(surge_due, now - 1)
            while due <= now:
                fire(random.choice(CLIENTS))
                due += random.expovariate(load["rps"])
            while load["surge_client"] and surge_due <= now:
                fire(load["surge_client"], "search")
                surge_due += 1 / max(load["surge_rps"], 1)
            await asyncio.sleep(0.01)


if __name__ == "__main__":
    asyncio.run(main())
