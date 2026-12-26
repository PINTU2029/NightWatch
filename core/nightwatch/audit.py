"""Append-only, hash-chained audit log. Editing any row breaks every hash after it."""
import hashlib
import json
from datetime import datetime, timezone

GENESIS = "0" * 64


def digest(prev: str, ts: str, actor: str, action: str, incident_id, detail: str) -> str:
    return hashlib.sha256(json.dumps([prev, ts, actor, action, incident_id, detail]).encode()).hexdigest()


async def record(pool, actor: str, action: str, incident_id: int | None, detail: str) -> None:
    async with pool.acquire() as c, c.transaction():
        await c.execute("SELECT pg_advisory_xact_lock(7001)")
        prev = await c.fetchval("SELECT hash FROM audit_log ORDER BY seq DESC LIMIT 1") or GENESIS
        ts = datetime.now(timezone.utc).isoformat()
        await c.execute(
            "INSERT INTO audit_log (ts,actor,action,incident_id,detail,prev_hash,hash) VALUES ($1,$2,$3,$4,$5,$6,$7)",
            ts, actor, action, incident_id, detail, prev, digest(prev, ts, actor, action, incident_id, detail))


async def verify(pool) -> dict:
    prev = GENESIS
    rows = await pool.fetch("SELECT * FROM audit_log ORDER BY seq")
    for r in rows:
        if r["prev_hash"] != prev or r["hash"] != digest(prev, r["ts"], r["actor"], r["action"], r["incident_id"], r["detail"]):
            return {"intact": False, "broken_at": r["seq"], "entries": len(rows)}
        prev = r["hash"]
    return {"intact": True, "entries": len(rows)}
