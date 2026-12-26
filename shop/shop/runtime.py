"""Everything a release needs at runtime: instrumented DB, payments client, disk, structured logs."""
import asyncio
import json
import logging
import shutil
import time
from collections import deque
from datetime import datetime, timezone

import asyncpg
import httpx
from prometheus_client import Counter, Gauge, Histogram

from . import settings as S

BUCKETS = (.001, .002, .003, .005, .0075, .01, .015, .02, .03, .04, .05, .075, .1, .15, .2, .3, .4, .5, .75, 1, 1.5, 2, 3, 4, 6, 10)
HTTP = Histogram("http_request_duration_seconds", "Request latency", ["route"], buckets=BUCKETS)
REQS = Counter("http_requests", "Requests", ["route", "status"])
DBQ = Histogram("db_query_duration_seconds", "Query latency incl. lock waits", buckets=BUCKETS)
DBACQ = Histogram("db_pool_wait_seconds", "Wait for a pooled connection", buckets=BUCKETS)
PAY = Histogram("payments_duration_seconds", "Payment provider latency", buckets=BUCKETS)
PAYR = Counter("payments_requests", "Payment calls", ["outcome"])
POOL_USED, POOL_MAX = Gauge("db_pool_in_use", "Checked-out connections"), Gauge("db_pool_max", "Pool size")
LAG = Histogram("event_loop_lag_seconds", "Event loop lag", buckets=BUCKETS)
RSS, MEMMAX = Gauge("memory_rss_bytes", "Resident memory"), Gauge("memory_limit_bytes", "Memory limit")
CPU = Gauge("cpu_percent", "Process CPU")
DISK, DISKMAX = Gauge("disk_used_bytes", "Data volume used"), Gauge("disk_quota_bytes", "Data volume quota")

LEVELS = {"DEBUG": 10, "INFO": 20, "WARNING": 30, "ERROR": 40}


class Reject(Exception):
    def __init__(self, status: int, reason: str):
        super().__init__(reason)
        self.status, self.reason = status, reason


class PaymentError(Exception):
    pass


class Disk:
    """Data volume with a quota. When it is full, writes fail exactly like ENOSPC."""

    def __init__(self):
        self.root = S.DATA_DIR
        self.used = 0
        for d in ("logs", "receipts", "backups"):
            (self.root / d).mkdir(parents=True, exist_ok=True)

    @property
    def quota(self) -> int:
        return S.DISK_QUOTA_MB * 1024 * 1024

    def breakdown(self) -> list[dict]:
        out = []
        for d in sorted(p for p in self.root.iterdir() if p.is_dir()):
            files = [f.stat() for f in d.rglob("*") if f.is_file()]
            out.append({"dir": f"/data/{d.name}", "mb": round(sum(f.st_size for f in files) / 1048576, 1),
                        "files": len(files),
                        "newest_write": datetime.fromtimestamp(max((f.st_mtime for f in files), default=0), timezone.utc).isoformat()})
        return out

    def refresh(self) -> None:
        self.used = int(sum(d["mb"] for d in self.breakdown()) * 1048576)
        DISK.set(self.used)
        DISKMAX.set(self.quota)

    def write(self, rel: str, data: str | bytes, append: bool = False) -> None:
        raw = data.encode() if isinstance(data, str) else data
        if self.used + len(raw) > self.quota:
            raise OSError(28, "No space left on device", f"/data/{rel}")
        with open(self.root / rel, "ab" if append else "wb") as f:
            f.write(raw)
        self.used += len(raw)

    def clear(self, name: str) -> float:
        before = self.used
        shutil.rmtree(self.root / name, ignore_errors=True)
        (self.root / name).mkdir(parents=True, exist_ok=True)
        self.refresh()
        return round((before - self.used) / 1048576, 1)


class Logs:
    """JSON logs: written to the data volume and shipped to NightWatch in batches."""

    def __init__(self, disk: Disk):
        self.disk, self.level, self.release, self.retention_mb = disk, "INFO", "", 12
        self.buffer: deque[dict] = deque(maxlen=4000)
        self.file_bytes = 0

    def emit(self, level: str, message: str, payload: bytes | None = None, **fields) -> None:
        if LEVELS[level] < LEVELS[self.level]:
            return
        rec = {"ts": datetime.now(timezone.utc).isoformat(), "level": level, "service": "shop",
               "release": self.release, "message": message, "fields": fields}
        self.buffer.append(rec)
        line = json.dumps(rec, default=str).encode() + (b" payload=" + payload if payload else b"") + b"\n"
        try:
            self.disk.write("logs/app.log", line, append=True)
            self.file_bytes += len(line)
            if self.file_bytes > self.retention_mb * 1048576 / 2:
                logs = self.disk.root / "logs"
                (logs / "app.log").replace(logs / "app.log.1")
                self.file_bytes = 0
                self.disk.refresh()
        except OSError:
            pass  # a logger must never take the request down with it

    async def ship(self) -> None:
        async with httpx.AsyncClient(timeout=3) as http:
            while True:
                await asyncio.sleep(1)
                batch = [self.buffer.popleft() for _ in range(min(len(self.buffer), 500))]
                if batch:
                    try:
                        await http.post(f"{S.NIGHTWATCH_URL}/ingest/logs", json=batch, headers={"x-ops-token": S.OPS_TOKEN})
                    except httpx.HTTPError:
                        logging.getLogger("shop").debug("log shipping failed")


class DB:
    def __init__(self, pool: asyncpg.Pool, size: int):
        self.pool, self.size = pool, size
        POOL_MAX.set(size)

    @classmethod
    async def open(cls, size: int) -> "DB":
        return cls(await asyncpg.create_pool(
            S.DATABASE_URL, min_size=size, max_size=size,
            server_settings={"application_name": "shop", "statement_timeout": "3000"}), size)

    async def acquire(self):
        t = time.perf_counter()
        try:
            conn = await self.pool.acquire(timeout=2)
        except (asyncio.TimeoutError, TimeoutError):
            raise TimeoutError(f"db pool exhausted: no free connection after 2s (pool size {self.size})") from None
        finally:
            DBACQ.observe(time.perf_counter() - t)
        return conn

    async def release(self, conn) -> None:
        await self.pool.release(conn)

    async def _run(self, method: str, sql: str, args):
        conn = await self.acquire()
        t = time.perf_counter()
        try:
            return await getattr(conn, method)(sql, *args)
        finally:
            DBQ.observe(time.perf_counter() - t)
            await self.release(conn)

    async def fetch(self, sql, *a): return await self._run("fetch", sql, a)
    async def fetchrow(self, sql, *a): return await self._run("fetchrow", sql, a)
    async def fetchval(self, sql, *a): return await self._run("fetchval", sql, a)

    def sample(self) -> None:
        POOL_USED.set(self.pool.get_size() - self.pool.get_idle_size())

    def kill(self) -> None:
        self.pool.terminate()


class Payments:
    def __init__(self, logs: Logs):
        self.http = httpx.AsyncClient(base_url=S.PAYMENTS_URL)
        self.logs, self.failover, self.config = logs, False, {}

    async def charge(self, cents: int, customer_id: int) -> str:
        path = ("/backup" if self.failover else "") + self.config["payments_charge_path"]
        t = time.perf_counter()
        outcome = "error"
        try:
            r = await self.http.post(path, json={"amount": cents, "customer": customer_id},
                                     timeout=self.config["payments_timeout_ms"] / 1000)
            outcome = str(r.status_code)
            if r.status_code != 200:
                raise PaymentError(f"payment provider returned HTTP {r.status_code} for POST {path}")
            return r.json()["charge_id"]
        except httpx.TimeoutException:
            outcome = "timeout"
            raise PaymentError(f"payment provider timed out after {self.config['payments_timeout_ms']}ms on POST {path}") from None
        except httpx.HTTPError as e:
            raise PaymentError(f"payment provider unreachable: {type(e).__name__}") from None
        finally:
            PAY.observe(time.perf_counter() - t)
            PAYR.labels(outcome).inc()


async def watch_loop_lag() -> None:
    while True:
        t = time.perf_counter()
        await asyncio.sleep(0.05)
        LAG.observe(max(time.perf_counter() - t - 0.05, 0))
