"""Checkout: check stock, charge the card, write the order."""


async def place_order(ctx, customer_id, product_id, qty, coupon):
    if qty < 1 or qty > 50:
        raise ctx.Reject(422, "quantity not allowed")

    price = await ctx.db.fetchval("SELECT price_cents FROM products WHERE id = $1", product_id)

    conn = await ctx.db.acquire()
    try:
        stock = await conn.fetchval("SELECT stock FROM inventory WHERE product_id = $1", product_id)
        if stock < qty:
            raise ctx.Reject(409, "out of stock")
    finally:
        await ctx.db.release(conn)

    total = ctx.pricing.total_cents(price, qty, coupon)
    charge_id = await ctx.payments.charge(total, customer_id)
    order_id = await ctx.db.fetchval(
        """INSERT INTO orders (customer_id, product_id, qty, total_cents, status)
           VALUES ($1, $2, $3, $4, 'paid') RETURNING id""",
        customer_id, product_id, qty, total,
    )
    ctx.disk.write(f"receipts/{order_id % 400}.txt", f"order {order_id} charge {charge_id} total {total}\n")
    return {"order_id": order_id, "total_cents": total}
