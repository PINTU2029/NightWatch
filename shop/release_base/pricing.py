"""Cart pricing."""

COUPONS = {"WELCOME10": 10, "FESTIVE20": 20}


def total_cents(unit_price_cents, qty, coupon=None):
    subtotal = unit_price_cents * qty
    discount = COUPONS.get(coupon, 0)
    return subtotal - subtotal * discount // 100
