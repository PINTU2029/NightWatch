import asyncio

import asyncpg
import pytest
from nightwatch import config as C
from nightwatch import db, incidents
from nightwatch.bus import Bus

SLOW, FINE = {("latency_p95_ms", "/orders"): 400.0}, {("latency_p95_ms", "/orders"): 4.0}
REPORT = {"headline": "h", "root_cause": "r", "category": "code_bug", "culprit_deploy_id": "abc1234", "confidence": .9, "evidence": [{"claim": "c", "source": "T1"}],
          "ruled_out": [], "action": {"type": "rollback_deploy", "params": {"deploy_id": "abc1234"}}, "action_reason": "x", "follow_ups": []}


@pytest.fixture
async def m(monkeypatch):
    try:
        await (await asyncpg.connect(C.DATABASE_URL.rsplit('/', 1)[0] + '/postgres')).close()
        pool = await db.connect()
    except OSError:
        pytest.skip("Postgres is not running")
    m = incidents.Manager(pool, Bus())
    m.learning = False
    calls = []

    class Reply:
        status_code = 200

        def json(self):
            return {"result": "Rolled back"}

    class Http:
        def __init__(self, **_): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *_): pass

        async def post(self, url, **kw):
            calls.append(kw["json"])
            await m.on_sample(SLOW)   # a scrape arrives while the action is still running
            return Reply()
    monkeypatch.setattr(incidents.httpx, "AsyncClient", Http)
    monkeypatch.setattr(m, "run_agent", lambda iid: asyncio.sleep(0))
    for _ in range(20):
        await m.on_sample(FINE)
    for _ in range(3):
        await m.on_sample(SLOW)
    await pool.execute("UPDATE incidents SET report=$2 WHERE id=$1", m.active, REPORT)
    await m.set_status("awaiting_approval")
    m.calls = calls
    yield m
    await pool.close()


async def test_only_one_of_two_simultaneous_approvals_runs(m):
    out = await asyncio.gather(m.approve(m.active, "asha"), m.approve(m.active, "ravi"), return_exceptions=True)
    assert sum(isinstance(o, PermissionError) for o in out) == 1
    assert m.calls == [REPORT["action"]]


async def test_scrape_during_the_action_does_not_end_the_recovery(m):
    iid = m.active
    await m.approve(iid, "asha")
    assert (await m.get(iid))["status"] == "remediating"


async def test_incident_closes_only_after_signals_recover(m):
    iid = m.active
    await m.approve(iid, "asha")
    m.acted_at -= 10
    for _ in range(incidents.RECOVERY_TICKS - 1):
        await m.on_sample(FINE)
    assert (await m.get(iid))["status"] == "remediating"
    await m.on_sample(FINE)
    assert (await m.get(iid))["status"] == "resolved"
    assert "Rolled back. Approved by asha." in await m.postmortem(iid)


async def test_rejecting_runs_nothing(m):
    await m.reject(m.active, "asha", "wrong deploy")
    assert m.calls == [] and m.status == "needs_human"
    with pytest.raises(PermissionError):
        await m.approve(m.active, "asha")


async def test_incident_stays_open_while_the_signal_is_only_half_way_back(m):
    for _ in range(40):
        await m.on_sample({("latency_p95_ms", "/orders"): 20.0})   # normal is 4, the alert line is 25
    assert m.active and m.status == "awaiting_approval"
