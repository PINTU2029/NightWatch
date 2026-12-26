"""The 20 ways to break the shop, with ground truth used ONLY by the benchmark scorer.

Nothing in NightWatch's agent can reach this file or its endpoints. The commit messages are the
kind a real engineer would write, so they never give the answer away.
"""
from dataclasses import dataclass, field


@dataclass
class Change:
    author: str
    message: str
    patches: list[tuple[str, str, str]] = field(default_factory=list)
    config: dict = field(default_factory=dict)
    up: list[str] = field(default_factory=list)
    down: list[str] = field(default_factory=list)


@dataclass
class Fault:
    key: str
    title: str
    categories: tuple[str, ...]
    actions: tuple[str, ...]
    change: Change | None = None
    infra: str | None = None
    before: tuple[str, ...] = ()
    after: tuple[str, ...] = ()
    button: str | None = None


# Harmless deploys used as red herrings.
NOISE = {
    "banner": Change("Aditi Rao", "Update shipping banner copy", config={"shipping_banner": "Free shipping over $45"}),
    "ttl": Change("Kabir Shah", "Raise product cache TTL to 45s", config={"cache_ttl_s": 45}),
    "coupon": Change("Meera Iyer", "Add SUMMER15 coupon", [("pricing.py", '"FESTIVE20": 20}', '"FESTIVE20": 20, "SUMMER15": 15}')]),
    "page": Change("Kabir Shah", "Show 30 orders per page instead of 40", config={"orders_page_size": 30}),
    "comment": Change("Aditi Rao", "Clarify order history docstring", [("orders.py", '"""Order history."""', '"""Order history, newest first."""')]),
}

INDEX_DROP = Change("Rohan Verma", "Clean up unused indexes on orders",
                    up=["DROP INDEX IF EXISTS orders_customer_created_idx"],
                    down=["CREATE INDEX IF NOT EXISTS orders_customer_created_idx ON orders (customer_id, created_at DESC)"])
R = ("rollback_deploy",)

FAULTS = [
    Fault("db_index", "Orders index dropped by a migration", ("missing_index",), R, INDEX_DROP, button="Slow the database"),
    Fault("memory_leak", "Product cache never evicts", ("memory_leak",), R, Change(
        "Kabir Shah", "Simplify product cache", [
            ("cache.py", "    if len(_entries) >= max_entries:\n        _entries.pop(next(iter(_entries)))\n", ""),
            ("catalog.py", 'f"product:{product_id}"', 'f"product:{product_id}:{request_id}"')]), button="Leak memory"),
    Fault("bad_deploy", "Unknown coupon crashes pricing", ("code_bug",), R, Change(
        "Meera Iyer", "Tidy coupon lookup", [
            ("pricing.py", "COUPONS.get(coupon, 0)", "COUPONS[coupon] if coupon else 0")]), button="Ship a bad deploy"),
    Fault("payments_outage", "Payment provider returns 503", ("dependency_failure",), ("failover_payments",),
          infra="payments_outage", before=("banner",), button="Fail the payments API"),
    Fault("disk_backup", "Backup job fills the disk", ("disk_exhaustion",), ("purge_backups",),
          infra="backup_job", before=("coupon",), button="Fill the disk"),
    Fault("n_plus_one", "N+1 queries in order history", ("inefficient_query",), R, Change(
        "Aditi Rao", "Include live stock in order history", [("orders.py",
            """    rows = await ctx.db.fetch(
        \"\"\"SELECT o.id, o.qty, o.total_cents, o.status, o.created_at, p.name
           FROM orders o JOIN products p ON p.id = o.product_id
           WHERE o.customer_id = $1
           ORDER BY o.created_at DESC LIMIT $2\"\"\",
        customer_id,
        ctx.config["orders_page_size"],
    )
    return [dict(r) for r in rows]""",
            """    orders = await ctx.db.fetch(
        "SELECT id, product_id, qty, total_cents, status, created_at FROM orders "
        "WHERE customer_id = $1 ORDER BY created_at DESC LIMIT $2",
        customer_id,
        ctx.config["orders_page_size"],
    )
    result = []
    for order in orders:
        name = await ctx.db.fetchval("SELECT name FROM products WHERE id = $1", order["product_id"])
        stock = await ctx.db.fetchval("SELECT stock FROM inventory WHERE product_id = $1", order["product_id"])
        result.append({**dict(order), "name": name, "in_stock": stock > 0})
    return result""")]), before=("banner",)),
    Fault("connection_leak", "Checkout leaks a DB connection when out of stock", ("connection_leak",), R, Change(
        "Rohan Verma", "Flatten stock check in checkout", [("checkout.py",
            """    try:
        stock = await conn.fetchval("SELECT stock FROM inventory WHERE product_id = $1", product_id)
        if stock < qty:
            raise ctx.Reject(409, "out of stock")
    finally:
        await ctx.db.release(conn)
""",
            """    stock = await conn.fetchval("SELECT stock FROM inventory WHERE product_id = $1", product_id)
    if stock < qty:
        raise ctx.Reject(409, "out of stock")
    await ctx.db.release(conn)
""")])),
    Fault("payment_timeout", "Payment timeout set below real latency", ("bad_config",), R, Change(
        "Kabir Shah", "Tighten payment timeout", config={"payments_timeout_ms": 20})),
    Fault("payment_path", "Payment endpoint path is wrong", ("bad_config",), R, Change(
        "Meera Iyer", "Move payments to the new endpoint", config={"payments_charge_path": "/v2/charge"})),
    Fault("cast_query", "Cast on indexed column disables the index", ("inefficient_query",), R, Change(
        "Rohan Verma", "Accept string customer ids", [
            ("orders.py", "WHERE o.customer_id = $1", "WHERE o.customer_id::text = $1"),
            ("orders.py", "        customer_id,\n", "        str(customer_id),\n")]), after=("ttl",)),
    Fault("cpu_burn", "Brute-force promo search blocks the event loop", ("blocking_code",), R, Change(
        "Meera Iyer", "Find the best promo pair at checkout", [("pricing.py",
            "    discount = COUPONS.get(coupon, 0)\n",
            """    best = 0
    for a in range(1300):
        for b in range(1300):
            best = max(best, (a * b) % 7)
    discount = COUPONS.get(coupon, 0) + best * 0
""")])),
    Fault("blocking_sleep", "time.sleep inside an async handler", ("blocking_code",), R, Change(
        "Aditi Rao", "Debounce double clicks on checkout", [
            ("checkout.py", '"""Checkout: check stock, charge the card, write the order."""\n',
             '"""Checkout: check stock, charge the card, write the order."""\nimport time\n'),
            ("checkout.py", "    price = await", "    time.sleep(0.12)  # give a duplicate click time to arrive\n    price = await")]),
          before=("page",)),
    Fault("validation", "Checkout rejects single-item carts", ("code_bug",), R, Change(
        "Kabir Shah", "Tighten quantity validation", [("checkout.py", "qty < 1 or qty > 50", "qty <= 1 or qty > 50")])),
    Fault("debug_logs", "Debug logging fills the disk", ("disk_exhaustion", "bad_config"), R, Change(
        "Rohan Verma", "More detail in logs for support tickets", config={"log_level": "DEBUG", "log_retention_mb": 100000}),
          before=("comment",)),
    Fault("schema_rename", "Migration renames a column the code still reads", ("schema_mismatch",), R, Change(
        "Meera Iyer", "Consistent naming for price columns",
        up=["ALTER TABLE products RENAME COLUMN price_cents TO unit_price_cents"],
        down=["ALTER TABLE products RENAME COLUMN unit_price_cents TO price_cents"])),
    Fault("wildcard_search", "Leading-wildcard search scans every product", ("inefficient_query",), R, Change(
        "Aditi Rao", "Search product descriptions too", [
            ("catalog.py", "WHERE lower(name) LIKE $1 ORDER BY", "WHERE name || ' ' || description ILIKE $1 ORDER BY"),
            ("catalog.py", '        q.lower() + "%",', '        "%" + q + "%",')])),
    Fault("index_hidden", "Dropped index with two innocent deploys after it", ("missing_index",), R, INDEX_DROP,
          after=("banner", "coupon")),
    Fault("payments_slow", "Payment provider is slow", ("dependency_failure",), ("failover_payments",),
          infra="payments_slow", before=("ttl",)),
    Fault("lock", "Idle transaction holds a table lock", ("lock_contention",), ("terminate_db_session",),
          infra="lock", before=("comment",)),
    Fault("traffic_surge", "One client floods search", ("traffic_surge",), ("block_client",),
          infra="surge", before=("page",)),
]
BY_KEY = {f.key: f for f in FAULTS}


def apply(files: dict[str, str], change: Change) -> dict[str, str]:
    import json
    out = dict(files)
    for name, old, new in change.patches:
        if old not in out[name]:
            raise ValueError(f"patch does not apply to {name}: {change.message}")
        out[name] = out[name].replace(old, new, 1)
    if change.config:
        out["config.json"] = json.dumps({**json.loads(out["config.json"]), **change.config}, indent=2, sort_keys=True) + "\n"
    return out
