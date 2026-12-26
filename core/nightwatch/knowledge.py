"""Runbooks and past incidents, searched with hybrid retrieval: pgvector similarity + Postgres full text,
merged with reciprocal rank fusion."""
import hashlib
import itertools
import math
import re

from . import config as C

DIM = 384
STOP = {"a", "an", "the", "is", "are", "was", "were", "of", "to", "in", "on", "for", "and", "or", "it", "its", "this", "that", "with", "by", "from", "at", "as", "be", "has", "have", "not"}


def hash_embed(text: str) -> list[float]:
    """Deterministic feature hashing over words and word pairs. No model download and no API key.
    It matches vocabulary, not meaning; set NW_EMBEDDER=fastembed for a real semantic model."""
    words = [re.sub(r"(ing|ed|es|s)$", "", w) for w in re.findall(r"[a-z0-9_]+", text.lower()) if w not in STOP]
    v = [0.0] * DIM
    for tok, w in [(t, 1.0) for t in words] + [(f"{a} {b}", .5) for a, b in itertools.pairwise(words)]:
        h = int.from_bytes(hashlib.blake2b(tok.encode(), digest_size=8).digest(), "big")
        v[h % DIM] += w if h >> 63 else -w
    n = math.sqrt(sum(x * x for x in v)) or 1
    return [x / n for x in v]


_model = None


def embed(text: str) -> list[float]:
    global _model
    if C.EMBEDDER == "fastembed":
        if _model is None:
            from fastembed import TextEmbedding
            _model = TextEmbedding("BAAI/bge-small-en-v1.5")  # 384 dimensions
        return [float(x) for x in next(iter(_model.embed([text])))]
    return hash_embed(text)


def vec(text: str) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in embed(text)) + "]"


async def upsert(pool, source: str, kind: str, title: str, body: str) -> None:
    await pool.execute(
        """INSERT INTO knowledge (source,kind,title,body,embedding) VALUES ($1,$2,$3,$4,$5::text::vector)
           ON CONFLICT (source) DO UPDATE SET title=$3, body=$4, embedding=$5::text::vector""",
        source, kind, title, body, vec(f"{title} {body}"))


async def load_runbooks(pool) -> int:
    files = sorted(C.RUNBOOKS.glob("*.md"))
    for f in files:
        text = f.read_text(encoding="utf-8")
        title = text.splitlines()[0].lstrip("# ").strip()
        await upsert(pool, f"runbook:{f.stem}", "runbook", title, text.split("\n", 1)[1].strip())
    return len(files)


async def search(pool, query: str, limit: int = 3) -> list[dict]:
    rows = await pool.fetch(
        """WITH v AS (SELECT id, row_number() OVER (ORDER BY embedding <=> $1::text::vector) r FROM knowledge
                      ORDER BY embedding <=> $1::text::vector LIMIT 20),
                q AS (SELECT to_tsquery('english', nullif(replace(plainto_tsquery('english',$2)::text, '&', '|'), '')) tq),
                t AS (SELECT k.id, row_number() OVER (ORDER BY ts_rank(k.tsv, q.tq) DESC) r FROM knowledge k, q
                      WHERE k.tsv @@ q.tq ORDER BY r LIMIT 20)
           SELECT k.source, k.kind, k.title, k.body,
                  coalesce(1.0/(60+v.r),0) + coalesce(1.0/(60+t.r),0) AS score
           FROM knowledge k LEFT JOIN v USING (id) LEFT JOIN t USING (id)
           WHERE v.id IS NOT NULL OR t.id IS NOT NULL ORDER BY score DESC LIMIT $3""",
        vec(query), query, limit)
    return [{**dict(r), "score": round(float(r["score"]), 4)} for r in rows]
