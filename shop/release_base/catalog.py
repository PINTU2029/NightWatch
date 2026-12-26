"""Product pages and search."""


async def get_product(ctx, product_id, request_id):
    cache_key = f"product:{product_id}"
    page = ctx.cache.get(cache_key)
    if page is None:
        row = await ctx.db.fetchrow(
            "SELECT id, name, description, price_cents FROM products WHERE id = $1", product_id
        )
        if row is None:
            return None
        page = {**dict(row), "banner": ctx.config["shipping_banner"], "gallery": ctx.render_gallery(product_id)}
        ctx.cache.put(cache_key, page, ctx.config["cache_ttl_s"], ctx.config["cache_max_entries"])
    return {k: v for k, v in page.items() if k != "gallery"}


async def search(ctx, q):
    rows = await ctx.db.fetch(
        "SELECT id, name FROM products WHERE lower(name) LIKE $1 ORDER BY lower(name) LIMIT 20",
        q.lower() + "%",
    )
    return [dict(r) for r in rows]
