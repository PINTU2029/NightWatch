"""Creates the shop database with enough rows that a missing index really hurts."""
import asyncio
import time
from urllib.parse import urlsplit, urlunsplit

import asyncpg

from . import settings as S

ORDERS_INDEX = "CREATE INDEX IF NOT EXISTS orders_customer_created_idx ON orders (customer_id, created_at DESC)"

SCHEMA = """
CREATE TABLE products (id int PRIMARY KEY, name text NOT NULL, description text NOT NULL, price_cents int NOT NULL);
CREATE TABLE inventory (product_id int PRIMARY KEY, stock int NOT NULL);
CREATE TABLE orders (
  id bigserial PRIMARY KEY, customer_id int NOT NULL, product_id int NOT NULL,
  qty int NOT NULL, total_cents int NOT NULL, status text NOT NULL, created_at timestamptz NOT NULL DEFAULT now());
"""


async def connect_when_ready(url: str, wait_s: float = 90) -> asyncpg.Connection:
    """After a laptop or Docker restart the app can come up before Postgres does, so wait instead of crashing."""
    deadline = time.monotonic() + wait_s
    while True:
        try:
            return await asyncpg.connect(url)
        except (OSError, asyncpg.CannotConnectNowError):
            if time.monotonic() > deadline:
                raise
            await asyncio.sleep(1)


async def ensure_database(url: str) -> None:
    parts = urlsplit(url)
    name = parts.path.lstrip("/")
    admin = await connect_when_ready(urlunsplit(parts._replace(path="/postgres")))
    try:
        if not await admin.fetchval("SELECT 1 FROM pg_database WHERE datname=$1", name):
            await admin.execute(f'CREATE DATABASE "{name}"')
    finally:
        await admin.close()


async def seed() -> None:
    await ensure_database(S.DATABASE_URL)
    c = await asyncpg.connect(S.DATABASE_URL)
    try:
        if not await c.fetchval("SELECT to_regclass('public.orders')"):
            async with c.transaction():
                await c.execute(SCHEMA)
                await c.execute("""
                  INSERT INTO products SELECT i,
                    (ARRAY['Wireless','Cotton','Steel','Bamboo','Leather','Ceramic','Solar','Folding','Vintage','Compact'])[1+i%10]
                    || ' ' || (ARRAY['Headphones','Lamp','Backpack','Bottle','Notebook','Keyboard','Chair','Mug','Jacket','Speaker'])[1+(i/10)%10]
                    || ' ' || i,
                    repeat(md5(i::text) || ' ', 6), 500 + (i*37)%20000
                  FROM generate_series(1,60000) i""")
                await c.execute("INSERT INTO inventory SELECT i, CASE WHEN i%10=0 THEN 0 ELSE 1000000 END FROM generate_series(1,60000) i")
                await c.execute("""
                  INSERT INTO orders (customer_id,product_id,qty,total_cents,status,created_at)
                  SELECT 1+(random()*4999)::int, 1+(random()*59999)::int, 1+(random()*4)::int, 500+(random()*20000)::int,
                         'paid', now() - random()*interval '180 days'
                  FROM generate_series(1,$1::int)""".replace("$1::int", str(S.ORDERS_ROWS)))
        await restore_schema(c)
        await c.execute("ANALYZE")
        # The investigator gets its own role that cannot write: safety is enforced by Postgres, not by a prompt.
        if not await c.fetchval("SELECT 1 FROM pg_roles WHERE rolname=$1", S.RO_USER):
            pw = S.RO_PASSWORD.replace("'", "''")
            await c.execute(f"""CREATE ROLE "{S.RO_USER}" LOGIN PASSWORD '{pw}'""")
        await c.execute(f"""
          ALTER ROLE "{S.RO_USER}" SET default_transaction_read_only = on;
          ALTER ROLE "{S.RO_USER}" SET statement_timeout = '4s';
          GRANT USAGE ON SCHEMA public TO "{S.RO_USER}";
          GRANT SELECT ON ALL TABLES IN SCHEMA public TO "{S.RO_USER}";
          GRANT pg_read_all_stats TO "{S.RO_USER}";""")
    finally:
        await c.close()


async def restore_schema(c: asyncpg.Connection) -> None:
    """Brings the schema back to what release_base expects (idempotent)."""
    if await c.fetchval("SELECT 1 FROM information_schema.columns WHERE table_name='products' AND column_name='unit_price_cents'"):
        await c.execute("ALTER TABLE products RENAME COLUMN unit_price_cents TO price_cents")
    await c.execute(ORDERS_INDEX)
    await c.execute("CREATE INDEX IF NOT EXISTS products_name_prefix_idx ON products (lower(name) text_pattern_ops)")


if __name__ == "__main__":
    asyncio.run(seed())
