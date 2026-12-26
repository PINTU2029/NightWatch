import asyncio
import json
import time
from urllib.parse import urlsplit, urlunsplit

import asyncpg

from . import config as C

SCHEMA = """
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS metrics (ts timestamptz NOT NULL, name text NOT NULL, route text NOT NULL DEFAULT '', value double precision NOT NULL);
CREATE INDEX IF NOT EXISTS metrics_name_ts ON metrics (name, route, ts DESC);
CREATE INDEX IF NOT EXISTS metrics_ts ON metrics (ts);
CREATE TABLE IF NOT EXISTS logs (ts timestamptz NOT NULL, level text NOT NULL, service text NOT NULL, release text, message text NOT NULL, fields jsonb NOT NULL DEFAULT '{}');
CREATE INDEX IF NOT EXISTS logs_ts ON logs (ts DESC);
CREATE TABLE IF NOT EXISTS deploys (
  id text PRIMARY KEY, version text NOT NULL, author text NOT NULL, message text NOT NULL, diff text NOT NULL,
  files text[] NOT NULL, kind text NOT NULL, deployed_at timestamptz NOT NULL, source jsonb NOT NULL);
CREATE TABLE IF NOT EXISTS incidents (
  id serial PRIMARY KEY, title text NOT NULL, status text NOT NULL, severity text NOT NULL, alerts jsonb NOT NULL,
  opened_at timestamptz NOT NULL DEFAULT now(), diagnosed_at timestamptz, approved_at timestamptz, resolved_at timestamptz,
  report jsonb, engine text, usage jsonb, approved_by text, action_result text);
CREATE TABLE IF NOT EXISTS steps (
  incident_id int NOT NULL REFERENCES incidents ON DELETE CASCADE, seq int NOT NULL, ts timestamptz NOT NULL DEFAULT now(),
  kind text NOT NULL, payload jsonb NOT NULL, PRIMARY KEY (incident_id, seq));
CREATE TABLE IF NOT EXISTS knowledge (
  id serial PRIMARY KEY, source text NOT NULL UNIQUE, kind text NOT NULL, title text NOT NULL, body text NOT NULL, embedding vector(384) NOT NULL,
  tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', title || ' ' || body)) STORED);
CREATE INDEX IF NOT EXISTS knowledge_tsv ON knowledge USING gin (tsv);
CREATE TABLE IF NOT EXISTS audit_log (
  seq bigserial PRIMARY KEY, ts text NOT NULL, actor text NOT NULL, action text NOT NULL, incident_id int, detail text NOT NULL,
  prev_hash text NOT NULL, hash text NOT NULL);
CREATE OR REPLACE FUNCTION audit_is_append_only() RETURNS trigger LANGUAGE plpgsql AS
  $$ BEGIN RAISE EXCEPTION 'audit_log is append-only'; END $$;
DROP TRIGGER IF EXISTS audit_guard ON audit_log;
CREATE TRIGGER audit_guard BEFORE UPDATE OR DELETE OR TRUNCATE ON audit_log EXECUTE FUNCTION audit_is_append_only();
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


async def _codec(conn):
    await conn.set_type_codec("jsonb", encoder=lambda v: json.dumps(v, default=str), decoder=json.loads, schema="pg_catalog")


async def connect(url: str = "") -> asyncpg.Pool:
    url = url or C.DATABASE_URL
    parts = urlsplit(url)
    name = parts.path.lstrip("/")
    admin = await connect_when_ready(urlunsplit(parts._replace(path="/postgres")))
    try:
        if not await admin.fetchval("SELECT 1 FROM pg_database WHERE datname=$1", name):
            await admin.execute(f'CREATE DATABASE "{name}"')
    finally:
        await admin.close()
    pool = await asyncpg.create_pool(url, min_size=2, max_size=12, init=_codec)
    await pool.execute(SCHEMA)
    return pool
