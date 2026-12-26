"""The incident lifecycle: open, investigate, wait for a human, act, verify recovery, learn."""
import asyncio
import logging
import time

import httpx

from . import audit, collector, knowledge, notify, postmortem
from . import config as C
from .agent.loop import investigate
from .agent.tools import Toolbox
from .bus import Bus
from .detector import Alert, Detector

log = logging.getLogger("nightwatch")
OPEN = ("investigating", "awaiting_approval", "remediating", "needs_human")
RECOVERY_TICKS = 4
RECOVERY_TIMEOUT_S = 90


class Manager:
    def __init__(self, pool, bus: Bus):
        self.pool, self.bus = pool, bus
        self.detector = Detector()
        self.derive = collector.Derive(C.WINDOW_S)
        self.latest: dict = {}
        self.active: int | None = None
        self.status = "ok"
        self.alerts: list[dict] = []
        self.healthy_ticks = 0
        self.acted_at = 0.0
        self.learning = True     # the benchmark turns this off so past incidents cannot leak answers
        self.misses = 0
        self.last_tick: dict = {}
        self.tasks: set[asyncio.Task] = set()
        self.step_lock = asyncio.Lock()

    def spawn(self, coro) -> None:
        t = asyncio.create_task(coro)
        self.tasks.add(t)

        def finished(t):
            self.tasks.discard(t)
            if not t.cancelled() and t.exception():
                log.error("background task failed", exc_info=t.exception())
        t.add_done_callback(finished)

    async def start(self) -> None:
        await self.pool.execute("UPDATE incidents SET status='closed' WHERE status = ANY($1::text[])", list(OPEN))
        self.spawn(self.scrape_loop())
        self.spawn(self.retention_loop())

    # ---- collecting ----------------------------------------------------------
    async def scrape_loop(self) -> None:
        async with httpx.AsyncClient(timeout=C.SCRAPE_S * 2.5) as http:
            while True:
                t = time.monotonic()
                try:
                    r = await http.get(f"{C.SHOP_URL}/metrics")
                    r.raise_for_status()
                    self.misses = 0
                    sample = self.derive.add(collector.parse(r.text))
                    if sample:
                        await self.on_sample(sample)
                except (httpx.HTTPError, ValueError):
                    self.misses += 1
                    self.bus.publish("tick", {"ts": time.time(), "reachable": False, "signals": {}})
                except Exception:
                    log.exception("scrape failed")
                await asyncio.sleep(max(0.1, C.SCRAPE_S - (time.monotonic() - t)))

    async def retention_loop(self) -> None:
        while True:
            await self.pool.execute("DELETE FROM metrics WHERE ts < now() - interval '24 hours'")
            await self.pool.execute("DELETE FROM logs WHERE ts < now() - interval '6 hours'")
            await asyncio.sleep(600)

    async def on_sample(self, sample: dict) -> None:
        self.latest = sample
        await self.pool.executemany("INSERT INTO metrics VALUES (now(),$1,$2,$3)", [(n, r, float(v)) for (n, r), v in sample.items()])
        alerts = self.detector.step(sample, learn=self.active is None)
        healthy = self.detector.healthy(sample)
        calm = self.detector.recovered(sample, self.alerts[0] if self.alerts else None, self.status == "remediating")
        self.healthy_ticks = self.healthy_ticks + 1 if calm else 0
        self.last_tick = {"ts": time.time(), "reachable": True, "healthy": healthy, "ready": self.ready(),
                          "signals": {f"{n}|{r}": v for (n, r), v in sample.items()},
                          "normal": {f"{n}|{r}": b for (n, r) in sample if (b := self.detector.baseline((n, r))) is not None}}
        self.bus.publish("tick", self.last_tick)
        if alerts and self.active is None:
            await self.open(alerts)
        elif alerts and self.status == "investigating":
            for a in alerts:
                known = next((x for x in self.alerts if x["signal"] == a.signal and x["route"] == a.route), None)
                if known is None:
                    self.alerts.append(a.dict())
                    await self.step("alert", {"text": a.message})
                elif a.value > known["value"]:   # keep the peak, because the first reading is only the start of the climb
                    known.update(value=a.value, message=a.message)
            await self.pool.execute("UPDATE incidents SET alerts=$2, title=$3 WHERE id=$1", self.active, self.alerts, self.alerts[0]["message"])
            await self.publish()
        elif self.active and self.status == "remediating":
            waited = time.monotonic() - self.acted_at
            if self.healthy_ticks >= RECOVERY_TICKS and waited > 6:
                await self.resolve("All signals are back to normal.")
            elif waited > RECOVERY_TIMEOUT_S:
                await self.set_status("needs_human")
                await self.step("note", {"text": "The action ran, but the signals are still abnormal. A human should take over."})
        elif self.active and self.status in ("awaiting_approval", "needs_human") and self.healthy_ticks >= 15:
            acted = await self.pool.fetchval("SELECT action_result IS NOT NULL FROM incidents WHERE id=$1", self.active)
            await self.resolve("The signals are back to normal. It took longer than expected after the action." if acted
                               else "The signals returned to normal without an action from NightWatch.")

    def ready(self) -> bool:
        return self.detector.baseline(("latency_p95_ms", "/orders")) is not None

    # ---- lifecycle -------------------------------------------------------------
    async def open(self, alerts: list[Alert]) -> None:
        alerts.sort(key=lambda a: (a.severity != "critical", -(a.value / max(a.baseline, .01))))
        self.alerts = [a.dict() for a in alerts]
        severity = "critical" if any(a.severity == "critical" for a in alerts) else "warning"
        self.status = "investigating"
        self.active = await self.pool.fetchval(
            "INSERT INTO incidents (title,status,severity,alerts) VALUES ($1,'investigating',$2,$3) RETURNING id", alerts[0].message, severity, self.alerts)
        await audit.record(self.pool, "detector", "incident_opened", self.active, alerts[0].message)
        await self.publish()
        for a in alerts:
            await self.step("alert", {"text": a.message})
        self.spawn(self.run_agent(self.active))

    async def run_agent(self, iid: int) -> None:
        await asyncio.sleep(2 * C.SCRAPE_S)  # lets related alerts arrive, so the agent sees the whole picture
        opened = await self.pool.fetchval("SELECT opened_at FROM incidents WHERE id=$1", iid)
        baselines = {k: b for k in list(self.detector.base) if (b := self.detector.baseline(k)) is not None}
        box = Toolbox(self.pool, opened, baselines, dict(self.latest))

        async def emit(kind, payload):
            if kind == "tool_call":
                box.latest = dict(self.latest)
            await self.step(kind, payload, iid)

        out = await investigate(box, list(self.alerts), emit)
        if self.active != iid:
            return
        r = out["report"]
        usage = {**out["usage"], "seconds": out["seconds"]}
        await self.pool.execute("UPDATE incidents SET report=$2, engine=$3, usage=$4, diagnosed_at=now() WHERE id=$1", iid, r, out["engine"], usage)
        await self.step("report", {"text": r["headline"], "report": r}, iid)
        await self.set_status("needs_human" if r["action"]["type"] == "escalate_to_human" else "awaiting_approval")
        await audit.record(self.pool, f"agent ({out['engine']})", "action_proposed", iid, f"{r['action']['type']} {r['action']['params']}: {r['headline']}")
        if await notify.slack(notify.blocks(await self.get(iid))):
            await self.step("note", {"text": "Posted the diagnosis to Slack."}, iid)

    async def approve(self, iid: int, who: str) -> dict:
        # The action comes from the stored report, never from the browser. The status check makes a double click harmless.
        inc = await self.pool.fetchrow(
            "UPDATE incidents SET status='remediating', approved_by=$2, approved_at=now() WHERE id=$1 AND status='awaiting_approval' RETURNING report", iid, who)
        if not inc:
            raise PermissionError("This incident is not waiting for approval")
        action = inc["report"]["action"]
        await audit.record(self.pool, who, "action_approved", iid, f"{action['type']} {action['params']}")
        # The recovery clock starts here, not after the action: a scrape can land while the action is still running.
        self.status, self.healthy_ticks, self.acted_at = "remediating", 0, time.monotonic()
        await self.publish()
        await self.step("action", {"text": f"{who} approved: {action['type'].replace('_', ' ')}."}, iid)
        try:
            async with httpx.AsyncClient(timeout=40) as http:
                r = await http.post(f"{C.SHOP_URL}/_ops/action", json=action, headers={"x-ops-token": C.OPS_TOKEN})
            if r.status_code != 200:
                raise RuntimeError(r.json().get("detail", f"HTTP {r.status_code}"))
            result = r.json()["result"]
        except (httpx.HTTPError, RuntimeError, ValueError) as e:
            await audit.record(self.pool, "nightwatch", "action_failed", iid, str(e) or type(e).__name__)
            await self.step("note", {"text": f"The action failed: {e or type(e).__name__}"}, iid)
            await self.set_status("needs_human")
            return {"ok": False, "error": str(e)}
        self.acted_at = time.monotonic()
        await self.pool.execute("UPDATE incidents SET action_result=$2 WHERE id=$1", iid, result)
        await audit.record(self.pool, "nightwatch", "action_executed", iid, result)
        await self.step("action", {"text": f"{result}. Watching for recovery."}, iid)
        return {"ok": True, "result": result}

    async def reject(self, iid: int, who: str, reason: str) -> None:
        ok = await self.pool.fetchval("UPDATE incidents SET status='needs_human' WHERE id=$1 AND status='awaiting_approval' RETURNING id", iid)
        if not ok:
            raise PermissionError("This incident is not waiting for approval")
        self.status = "needs_human"
        await audit.record(self.pool, who, "action_rejected", iid, reason or "no reason given")
        await self.step("note", {"text": f"{who} rejected the action{': ' + reason if reason else ''}."}, iid)
        await self.publish()

    async def resolve(self, text: str) -> None:
        iid = self.active
        self.active, self.status, self.alerts = None, "ok", []
        await self.pool.execute("UPDATE incidents SET status='resolved', resolved_at=now() WHERE id=$1", iid)
        await self.step("recovered", {"text": text}, iid)
        await audit.record(self.pool, "nightwatch", "incident_resolved", iid, text)
        inc = await self.get(iid)
        self.bus.publish("incident", inc)
        if self.learning and inc["report"] and inc["report"]["category"] != "unknown" and inc["approved_by"]:
            r = inc["report"]
            body = (f"Symptoms: {'; '.join(a['message'] for a in inc['alerts'])}. Cause: {r['root_cause']} "
                    f"Fixed by: {r['action']['type']}. {inc['action_result']}")
            await knowledge.upsert(self.pool, f"incident:{iid}", "incident", r["headline"], body)
        await notify.slack({"text": f"Incident {iid} resolved. {text}"})

    # ---- helpers --------------------------------------------------------------------
    async def set_status(self, status: str) -> None:
        self.status = status
        await self.pool.execute("UPDATE incidents SET status=$2 WHERE id=$1", self.active, status)
        await self.publish()

    async def step(self, kind: str, payload: dict, iid: int | None = None) -> None:
        iid = iid or self.active
        async with self.step_lock:
            row = await self.pool.fetchrow(
                """INSERT INTO steps (incident_id, seq, kind, payload)
                   SELECT $1, coalesce(max(seq),0)+1, $2, $3 FROM steps WHERE incident_id=$1 RETURNING seq, ts""", iid, kind, payload)
        self.bus.publish("step", {"incident_id": iid, "seq": row["seq"], "ts": row["ts"].isoformat(), "kind": kind, "payload": payload})

    async def get(self, iid: int) -> dict | None:
        r = await self.pool.fetchrow("SELECT * FROM incidents WHERE id=$1", iid)
        return dict(r) if r else None

    async def steps(self, iid: int) -> list[dict]:
        return [dict(r) for r in await self.pool.fetch("SELECT seq, ts, kind, payload FROM steps WHERE incident_id=$1 ORDER BY seq", iid)]

    async def publish(self) -> None:
        self.bus.publish("incident", await self.get(self.active))

    async def postmortem(self, iid: int) -> str | None:
        inc = await self.get(iid)
        return postmortem.render(inc, await self.steps(iid)) if inc else None
