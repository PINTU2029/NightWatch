import asyncio
import hmac
import json
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timedelta

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse, StreamingResponse
from pydantic import BaseModel, Field

from . import audit, db, knowledge
from . import config as C
from .agent.tools import redact
from .bus import Bus
from .incidents import Manager

logging.basicConfig(level="INFO", format="%(asctime)s %(levelname)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel("WARNING")
bus = Bus()
m: Manager


@asynccontextmanager
async def lifespan(_: FastAPI):
    global m
    pool = await db.connect()
    n = await knowledge.load_runbooks(pool)
    logging.getLogger("nightwatch").info("engine: %s, runbooks: %d", C.LLM_PROVIDER, n)
    m = Manager(pool, bus)
    await m.start()
    yield
    for t in list(m.tasks):
        t.cancel()
    await pool.close()


app = FastAPI(title="NightWatch", lifespan=lifespan)


def same(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


def machine(x_ops_token: str = Header("")):
    if not same(x_ops_token, C.OPS_TOKEN):
        raise HTTPException(403, "bad ops token")


def approver(x_approver_token: str = Header("")):
    if C.APPROVER_TOKEN and not same(x_approver_token, C.APPROVER_TOKEN):
        raise HTTPException(401, "Enter the approver passcode to run or reject actions")


# ---- ingestion: any service or CI pipeline can post here ---------------------------
class LogLine(BaseModel):
    ts: datetime
    level: str
    service: str
    release: str = ""
    message: str
    fields: dict = {}


class DeployIn(BaseModel):
    id: str
    version: str
    author: str
    message: str
    diff: str = ""
    files: list[str] = []
    kind: str = "deploy"
    deployed_at: datetime
    source: dict[str, str] = {}


@app.post("/ingest/logs", dependencies=[Depends(machine)])
async def ingest_logs(lines: list[LogLine]):
    await m.pool.executemany(
        "INSERT INTO logs VALUES ($1,$2,$3,$4,$5,$6)",
        [(x.ts, x.level, x.service, x.release, redact(x.message)[:2000], x.fields) for x in lines])
    return {"stored": len(lines)}


@app.post("/ingest/deploys", dependencies=[Depends(machine)])
async def ingest_deploy(d: DeployIn):
    await m.pool.execute(
        """INSERT INTO deploys VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9) ON CONFLICT (id) DO NOTHING""",
        d.id, d.version, d.author, d.message, d.diff, d.files, d.kind, d.deployed_at, d.source)
    await audit.record(m.pool, d.author, d.kind, None, f"{d.version}: {d.message}")
    bus.publish("deploy", {k: v for k, v in d.model_dump(mode="json").items() if k not in ("source", "diff")})
    return {"ok": True}


# ---- dashboard -----------------------------------------------------------------------
@app.get("/api/state")
async def state():
    deploys = await m.pool.fetch("SELECT id, version, author, message, files, kind, deployed_at FROM deploys ORDER BY deployed_at DESC LIMIT 12")
    inc = await m.get(m.active) if m.active else None
    return {"engine": C.LLM_MODEL or {"rules": "rules engine", "anthropic": "claude-sonnet-5-6"}.get(C.LLM_PROVIDER, C.LLM_PROVIDER),
            "provider": C.LLM_PROVIDER, "needs_passcode": bool(C.APPROVER_TOKEN), "slack": bool(C.SLACK_WEBHOOK_URL),
            "tick": m.last_tick, "incident": inc, "steps": await m.steps(m.active) if inc else [], "deploys": [dict(d) for d in deploys]}


@app.get("/api/metrics")
async def metrics(minutes: int = 5, end: datetime | None = None):
    minutes = min(max(minutes, 1), 60)
    rows = await m.pool.fetch(
        "SELECT ts, name, route, value FROM metrics WHERE ts > coalesce($2, now()) - $1::interval AND ts <= coalesce($2, now()) ORDER BY ts",
        timedelta(minutes=minutes), end)
    out: dict[str, list] = {}
    for r in rows:
        out.setdefault(f"{r['name']}|{r['route']}", []).append([round(r["ts"].timestamp(), 1), r["value"]])
    return out


@app.get("/api/stream")
async def stream(request: Request):
    async def gen():
        q = bus.subscribe()
        try:
            yield "retry: 2000\n\n"
            while not await request.is_disconnected():
                try:
                    kind, data = await asyncio.wait_for(q.get(), 15)
                    yield f"event: {kind}\ndata: {json.dumps(data, default=str)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
        finally:
            bus.unsubscribe(q)
    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"})


@app.get("/api/incidents")
async def incidents(limit: int = 50):
    rows = await m.pool.fetch("SELECT * FROM incidents ORDER BY id DESC LIMIT $1", min(limit, 200))
    return [dict(r) for r in rows]


@app.get("/api/incidents/{iid}")
async def incident(iid: int):
    inc = await m.get(iid)
    if not inc:
        raise HTTPException(404, "No such incident")
    return {"incident": inc, "steps": await m.steps(iid)}


@app.get("/api/incidents/{iid}/postmortem")
async def get_postmortem(iid: int):
    text = await m.postmortem(iid)
    if text is None:
        raise HTTPException(404, "No such incident")
    return PlainTextResponse(text, media_type="text/markdown; charset=utf-8")


class Decision(BaseModel):
    who: str = Field(min_length=1, max_length=60)
    reason: str = Field("", max_length=400)


@app.post("/api/incidents/{iid}/approve", dependencies=[Depends(approver)])
async def approve(iid: int, d: Decision):
    try:
        out = await m.approve(iid, d.who)
    except PermissionError as e:
        raise HTTPException(409, str(e)) from None
    return JSONResponse(out, 200 if out["ok"] else 502)


@app.post("/api/incidents/{iid}/reject", dependencies=[Depends(approver)])
async def reject(iid: int, d: Decision):
    try:
        await m.reject(iid, d.who, d.reason)
    except PermissionError as e:
        raise HTTPException(409, str(e)) from None
    return {"ok": True}


async def shop(method: str, path: str):
    try:
        async with httpx.AsyncClient(timeout=60) as http:
            r = await http.request(method, f"{C.SHOP_URL}/_ops/{path}", headers={"x-ops-token": C.OPS_TOKEN})
    except httpx.HTTPError:
        raise HTTPException(502, "The demo shop is not reachable") from None
    if r.status_code != 200:
        try:
            detail = r.json()["detail"]
        except (ValueError, KeyError, TypeError):  # a crash in the shop answers with plain text
            detail = "The demo shop had an internal error. Press Restore the shop and try again"
        raise HTTPException(r.status_code, detail)
    return r.json()


@app.get("/api/chaos")
async def chaos_list():
    # Ground truth stays behind: the dashboard only needs names.
    return [{k: f[k] for k in ("key", "title", "button")} for f in await shop("GET", "faults")]


@app.post("/api/chaos/reset")
async def chaos_reset():
    await shop("POST", "reset")
    return {"ok": True}


@app.post("/api/chaos/{key}")
async def chaos(key: str):
    if m.active:
        raise HTTPException(409, "Finish the open incident first, or restore the shop")
    if not m.ready():
        raise HTTPException(409, "NightWatch is still learning what normal looks like. Try again in a few seconds")
    await shop("POST", f"faults/{key}")
    return {"ok": True}


@app.get("/api/audit")
async def audit_log(limit: int = 200):
    rows = await m.pool.fetch("SELECT * FROM audit_log ORDER BY seq DESC LIMIT $1", min(limit, 1000))
    return {"check": await audit.verify(m.pool), "entries": [dict(r) for r in rows]}


@app.get("/api/knowledge")
async def knowledge_search(q: str):
    return await knowledge.search(m.pool, q[:300], 5)


@app.get("/api/benchmark")
async def benchmark():
    return [json.loads(f.read_text(encoding="utf-8")) for f in sorted((C.BENCH_DIR / "results").glob("*.json"))]


@app.post("/_ops/learning/{on}", dependencies=[Depends(machine)])
async def learning(on: bool):
    m.learning = on
    return {"learning": on}


@app.get("/healthz")
async def healthz():
    return {"ok": True}
