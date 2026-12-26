"""Order history."""


async def list_orders(ctx, customer_id):
    rows = await ctx.db.fetch(
        """SELECT o.id, o.qty, o.total_cents, o.status, o.created_at, p.name
           FROM orders o JOIN products p ON p.id = o.product_id
           WHERE o.customer_id = $1
           ORDER BY o.created_at DESC LIMIT $2""",
        customer_id,
        ctx.config["orders_page_size"],
    )
    return [dict(r) for r in rows]
