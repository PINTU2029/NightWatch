"""The demo shop. Public routes serve the active release; /_ops is the control plane."""
import asyncio
import ctypes
import gc
import json
import time
import traceback
import uuid
from contextlib import asynccontextmanager
from types import SimpleNamespace

import asyncpg
import httpx
import psutil
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel

from . import faults as F
from . import runtime as rt
from . import seed
from . import settings as S
from .releases import Deploy, Releases


def trim_memory() -> None:
    gc.collect()
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except OSError:
        pass


class Shop:
    def __init__(self):
        self.disk = rt.Disk()
        self.logs = rt.Logs(self.disk)
        self.payments = rt.Payments(self.logs)
        self.releases = Releases()
        self.db: rt.DB | None = None
        self.ctx = SimpleNamespace()
        self.blocked: set[str] = set()
        self.load = {"rps": S.BASE_RPS, "surge_client": None, "surge_rps": 0}
        self.lock_conn: asyncpg.Connection | None = None
        self.backup_task: asyncio.Task | None = None
        self.proc = psutil.Process()
        self.mutex = asyncio.Lock()

    # ---- releases -------------------------------------------------------
    async def activate(self, version: str) -> None:
        mods, cfg = self.releases.load(version)
        old = self.db
        self.db = await rt.DB.open(cfg["db_pool_size"])
        self.payments.config = cfg
        self.logs.level, self.logs.release, self.logs.retention_mb = cfg["log_level"], version, cfg["log_retention_mb"]
        self.ctx = SimpleNamespace(**vars(mods), db=self.db, config=cfg, payments=self.payments, disk=self.disk,
                                   Reject=rt.Reject, render_gallery=lambda pid: bytes([pid % 251]) * 500_000)
        del mods
        if old:
            async def retire():
                await asyncio.sleep(0.5)
                old.kill()
                # Requests in flight during the switch still hold the old release and its cache, so the memory
                # can only go back to the system once they have finished.
                for _ in range(3):
                    await asyncio.sleep(1)
                    trim_memory()
            asyncio.create_task(retire())
        trim_memory()

    async def announce(self, d: Deploy) -> None:
        """What a CI/CD pipeline would do: tell NightWatch a deploy happened."""
        async with httpx.AsyncClient(timeout=4) as http:
            for _ in range(5):
                try:
                    await http.post(f"{S.NIGHTWATCH_URL}/ingest/deploys", headers={"x-ops-token": S.OPS_TOKEN},
                                    json={**d.public(), "source": self.releases.files(d.version)})
                    return
                except httpx.HTTPError:
                    await asyncio.sleep(1)

    async def migrate(self, statements) -> None:
        if not statements:
            return
        c = await asyncpg.connect(S.DATABASE_URL, server_settings={"application_name": "migrations"})
        try:
            for s in statements:
                await c.execute(s)
        finally:
            await c.close()

    async def deploy(self, ch: F.Change) -> Deploy:
        files = F.apply(self.releases.files(self.releases.current.version), ch)
        d = self.releases.create(ch.author, ch.message, files, ch.up, ch.down)
        await self.migrate(ch.up)
        await self.activate(d.version)
        self.logs.emit("INFO", f"deploy finished: {d.version}", author=d.author)
        await self.announce(d)
        return d

    async def rollback(self, deploy_id: str) -> str:
        target, undo = self.releases.before(deploy_id)
        for d in undo:
            await self.migrate(d.migration_down)
        new = self.releases.create("nightwatch", f"Roll back to {target.version}", self.releases.files(target.version), kind="rollback")
        await self.activate(new.version)
        if any("log_" in d.diff for d in undo):
            self.disk.clear("logs")
            self.logs.file_bytes = 0
        await self.announce(new)
        return f"Rolled back to {target.version} (released as {new.version})"

    # ---- infrastructure faults and their remedies ------------------------
    async def set_payments(self, mode: str) -> None:
        async with httpx.AsyncClient(timeout=3) as http:
            (await http.post(f"{S.PAYMENTS_URL}/_ops/mode/{mode}", headers={"x-ops-token": S.OPS_TOKEN})).raise_for_status()

    async def run_backups(self) -> None:
        n = 0
        while True:
            try:
                self.disk.write(f"backups/orders-{n:04d}.dump", b"\0" * 6_000_000)
                n += 1
            except OSError:
                pass
            await asyncio.sleep(1)

    async def infra(self, kind: str) -> None:
        if kind == "payments_outage":
            await self.set_payments("outage")
        elif kind == "payments_slow":
            await self.set_payments("slow")
        elif kind == "backup_job":
            self.backup_task = asyncio.create_task(self.run_backups())
        elif kind == "surge":
            self.load.update(surge_client="partner-feed-7", surge_rps=110)
        elif kind == "lock":
            self.lock_conn = await asyncpg.connect(S.DATABASE_URL, server_settings={"application_name": "inventory-sync"})
            await self.lock_conn.execute("BEGIN; LOCK TABLE inventory IN ACCESS EXCLUSIVE MODE")

    async def stop_infra(self) -> None:
        if self.backup_task:
            self.backup_task.cancel()
            self.backup_task = None
        if self.lock_conn:
            self.lock_conn.terminate()
            self.lock_conn = None
        self.load.update(surge_client=None, surge_rps=0)
        self.blocked.clear()
        self.payments.failover = False
        await self.set_payments("ok")

    async def reset(self) -> None:
        """Back to a healthy shop, whatever state it is in."""
        await self.stop_infra()
        c = await asyncpg.connect(S.DATABASE_URL)
        try:
            await seed.restore_schema(c)
        finally:
            await c.close()
        base = {p.name: p.read_text() for p in S.RELEASE_BASE.iterdir() if p.is_file()}
        if self.releases.files(self.releases.current.version) != base:
            d = self.releases.create("release-bot", "Restore known-good build", base)
            await self.activate(d.version)
            await self.announce(d)
        for d in ("backups", "logs"):
            self.disk.clear(d)
        self.logs.file_bytes = 0
        trim_memory()

    async def action(self, kind: str, params: dict) -> str:
        if kind == "rollback_deploy":
            return await self.rollback(params["deploy_id"])
        if kind == "failover_payments":
            self.payments.failover = True
            return "Payments now go to the backup provider"
        if kind == "purge_backups":
            if self.backup_task:
                self.backup_task.cancel()
                self.backup_task = None
            return f"Stopped the backup job and freed {self.disk.clear('backups')} MB"
        if kind == "terminate_db_session":
            c = await asyncpg.connect(S.DATABASE_URL)
            try:
                app_name = await c.fetchval("SELECT application_name FROM pg_stat_activity WHERE pid=$1 AND datname=current_database()", int(params["pid"]))
                if app_name is None:
                    raise HTTPException(409, "That database session no longer exists")
                await c.execute("SELECT pg_terminate_backend($1)", int(params["pid"]))
            finally:
                await c.close()
            return f"Terminated session {params['pid']} ({app_name})"
        if kind == "block_client":
            self.blocked.add(str(params["client_id"]))
            return f"Client {params['client_id']} is now rate limited"
        if kind == "restart_service":
            await self.activate(self.releases.current.version)
            return "Service restarted"
        raise HTTPException(400, f"unknown action {kind}")

    async def housekeeping(self) -> None:
        self.proc.cpu_percent()
        while True:
            rss = self.proc.memory_info().rss
            rt.RSS.set(rss)
            rt.MEMMAX.set(S.MEMORY_LIMIT_MB * 1048576)
            rt.CPU.set(self.proc.cpu_percent())
            self.db.sample()
            self.disk.refresh()
            if rss > S.MEMORY_LIMIT_MB * 1048576:
                self.logs.emit("ERROR", f"worker exceeded memory limit ({rss // 1048576} MB of {S.MEMORY_LIMIT_MB} MB), recycling worker")
                await self.activate(self.releases.current.version)
            await asyncio.sleep(1)


shop: Shop


@asynccontextmanager
async def lifespan(_: FastAPI):
    global shop
    await seed.seed()
    shop = Shop()
    base = {p.name: p.read_text() for p in S.RELEASE_BASE.iterdir() if p.is_file()}
    d = shop.releases.create("release-bot", "Baseline build", base)
    await shop.activate(d.version)
    for n in ("backups", "logs"):
        shop.disk.clear(n)
    tasks = [asyncio.create_task(t) for t in
             (shop.logs.ship(), rt.watch_loop_lag(), shop.housekeeping(), shop.announce(d))]
    yield
    for t in tasks:
        t.cancel()


app = FastAPI(title="Demo shop", lifespan=lifespan)


@app.middleware("http")
async def observe(request: Request, call_next):
    path = request.url.path
    if path.startswith("/_ops") or path in ("/metrics", "/healthz"):
        return await call_next(request)
    route = "/products/{id}" if path.startswith("/products/") else path
    if route not in ("/orders", "/products/{id}", "/search", "/checkout"):
        return JSONResponse({"error": "not found"}, 404)
    client, rid = request.headers.get("x-client-id", "unknown")[:60], uuid.uuid4().hex[:10]
    request.state.rid = rid
    t = time.perf_counter()
    err = {}
    if client in shop.blocked:
        response = JSONResponse({"error": "rate limited"}, 429)
    else:
        try:
            response = await call_next(request)
        except rt.Reject as e:
            response, err = JSONResponse({"error": e.reason}, e.status), {"reason": e.reason}
        except Exception as e:  # noqa: BLE001 - this is the service's last line of defence
            status = 502 if isinstance(e, rt.PaymentError) else 500
            response = JSONResponse({"error": "internal error"}, status)
            tb = [f"{f.filename.split('/')[-2]}/{f.filename.split('/')[-1]}:{f.lineno} in {f.name}: {f.line}"
                  for f in traceback.extract_tb(e.__traceback__) if "releases" in f.filename or "/shop/" in f.filename]
            shop.logs.emit("ERROR", f"{type(e).__name__}: {e}", route=route, request_id=rid, client=client, traceback=tb[-5:])
    ms = (time.perf_counter() - t) * 1000
    rt.HTTP.labels(route).observe(ms / 1000)
    rt.REQS.labels(route, response.status_code).inc()
    shop.logs.emit("INFO" if response.status_code < 400 else "WARNING", f"{request.method} {route} {response.status_code}",
                   route=route, status=response.status_code, ms=round(ms, 1), client=client, request_id=rid, **err)
    if shop.logs.level == "DEBUG":
        shop.logs.emit("DEBUG", f"full request dump for {route}", payload=b"x" * 280_000, route=route)
    return response


class Checkout(BaseModel):
    customer_id: int
    product_id: int
    qty: int = 1
    coupon: str | None = None


@app.get("/orders")
async def orders(customer_id: int):
    return await shop.ctx.orders.list_orders(shop.ctx, customer_id)


@app.get("/products/{product_id}")
async def product(product_id: int, request: Request):
    p = await shop.ctx.catalog.get_product(shop.ctx, product_id, request.state.rid)
    if p is None:
        raise HTTPException(404)
    return p


@app.get("/search")
async def search(q: str):
    return await shop.ctx.catalog.search(shop.ctx, q)


@app.post("/checkout")
async def checkout(b: Checkout):
    return await shop.ctx.checkout.place_order(shop.ctx, b.customer_id, b.product_id, b.qty, b.coupon)


@app.get("/healthz")
async def healthz():
    return {"ok": True, "release": shop.releases.current.version}


@app.get("/metrics")
async def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


# ---- control plane ---------------------------------------------------------
def ops(x_ops_token: str = Header("")):
    if x_ops_token != S.OPS_TOKEN:
        raise HTTPException(403, "bad ops token")


class Action(BaseModel):
    type: str
    params: dict = {}


@app.get("/_ops/load", dependencies=[Depends(ops)])
async def load():
    return shop.load


@app.get("/_ops/disk", dependencies=[Depends(ops)])
async def disk():
    return {"used_mb": round(shop.disk.used / 1048576, 1), "quota_mb": S.DISK_QUOTA_MB, "directories": shop.disk.breakdown()}


@app.get("/_ops/faults", dependencies=[Depends(ops)])
async def list_faults():
    return [{"key": f.key, "title": f.title, "button": f.button, "categories": f.categories, "actions": f.actions,
             "is_deploy": f.change is not None} for f in F.FAULTS]


@app.post("/_ops/faults/{key}", dependencies=[Depends(ops)])
async def inject(key: str):
    f = F.BY_KEY.get(key)
    if not f:
        raise HTTPException(404)
    async with shop.mutex:
        for n in f.before:
            await shop.deploy(F.NOISE[n])
        culprit = await shop.deploy(f.change) if f.change else None
        if f.infra:
            await shop.infra(f.infra)
        for n in f.after:
            await shop.deploy(F.NOISE[n])
    return {"key": key, "culprit_deploy_id": culprit.id if culprit else None}


@app.post("/_ops/reset", dependencies=[Depends(ops)])
async def reset():
    async with shop.mutex:
        await shop.reset()
    return {"ok": True}


@app.post("/_ops/action", dependencies=[Depends(ops)])
async def action(a: Action):
    async with shop.mutex:
        try:
            return {"result": await shop.action(a.type, a.params)}
        except KeyError as e:
            raise HTTPException(409, f"cannot run {a.type}: unknown {json.dumps(str(e))}")
