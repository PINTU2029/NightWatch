"""A stand-in payment provider with a healthy backup, so dependency failures are real HTTP failures."""
import asyncio
import random
import uuid

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse

from . import settings as S

app = FastAPI(title="Payments provider (mock)")
state = {"mode": "ok"}


async def charge(mode: str):
    if mode == "outage":
        await asyncio.sleep(0.01)
        return JSONResponse({"error": "upstream unavailable"}, 503)
    await asyncio.sleep(random.uniform(0.9, 1.2) if mode == "slow" else random.uniform(0.025, 0.045))
    return {"charge_id": f"ch_{uuid.uuid4().hex[:12]}"}


@app.post("/v1/charge")
async def primary():
    return await charge(state["mode"])


@app.post("/backup/v1/charge")
async def backup():
    return await charge("ok")


@app.post("/_ops/mode/{mode}")
async def set_mode(mode: str, x_ops_token: str = Header("")):
    if x_ops_token != S.OPS_TOKEN:
        raise HTTPException(403)
    if mode not in ("ok", "slow", "outage"):
        raise HTTPException(400)
    state["mode"] = mode
    return state


@app.get("/healthz")
async def health():
    return {"ok": True}
