import asyncpg
import pytest
from nightwatch import audit, db, knowledge
from nightwatch import config as C


@pytest.fixture
async def pool():
    try:
        await (await asyncpg.connect(C.DATABASE_URL.rsplit('/', 1)[0] + '/postgres')).close()
        p = await db.connect()
    except OSError:
        pytest.skip("Postgres is not running")
    yield p
    await p.close()


async def test_audit_log_is_append_only_and_detects_tampering(pool):
    await audit.record(pool, "asha", "action_approved", None, "rollback")
    await audit.record(pool, "nightwatch", "action_executed", None, "done")
    assert (await audit.verify(pool))["intact"]
    for sql in ("UPDATE audit_log SET actor='x'", "DELETE FROM audit_log", "TRUNCATE audit_log"):
        with pytest.raises(asyncpg.RaiseError):
            await pool.execute(sql)
    # Even someone who can disable the trigger leaves a broken chain behind.
    async with pool.acquire() as c:
        tx = c.transaction()
        await tx.start()
        await c.execute("ALTER TABLE audit_log DISABLE TRIGGER audit_guard")
        await c.execute("UPDATE audit_log SET actor='mallory' WHERE seq=(SELECT max(seq) FROM audit_log)")

        class One:
            async def fetch(self, q):
                return await c.fetch(q)
        assert not (await audit.verify(One()))["intact"]
        await tx.rollback()


@pytest.mark.parametrize("query,expected", [
    ("no free connection, db pool exhausted", "runbook:connection-pool"),
    ("payment provider returns 503", "runbook:payment-provider"),
    ("disk almost full, backups growing", "runbook:disk-full"),
    ("session idle in transaction holds a lock", "runbook:lock-contention"),
])
async def test_search_finds_the_right_runbook(pool, query, expected):
    assert await knowledge.load_runbooks(pool) == 9
    assert (await knowledge.search(pool, query))[0]["source"] == expected


async def test_agent_database_login_cannot_write():
    try:
        c = await asyncpg.connect(C.SHOP_RO_URL)
    except (OSError, asyncpg.PostgresError):
        pytest.skip("the shop database is not seeded")
    try:
        with pytest.raises(asyncpg.ReadOnlySQLTransactionError):
            await c.execute("DELETE FROM orders WHERE id = -1")
        await c.execute("SET default_transaction_read_only = off")   # even after switching the guard off
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await c.execute("DELETE FROM orders WHERE id = -1")
    finally:
        await c.close()
