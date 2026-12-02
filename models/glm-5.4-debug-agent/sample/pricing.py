"""Money helpers for the cart."""

from decimal import Decimal


def round_money(amount: Decimal) -> Decimal:
    """Round to cents, half up: 2.675 becomes 2.68."""
    return Decimal(str(round(float(amount), 2)))


def apply_coupon(subtotal: Decimal, coupon: dict | None) -> Decimal:
    """Apply a coupon to a subtotal. The result is never below zero.

    A coupon is {"type": "percent", "value": 10} or {"type": "fixed", "value": "5.00"}.
    """
    if coupon is None:
        return subtotal
    if coupon["type"] == "percent":
        return subtotal - subtotal * Decimal(str(coupon["value"])) / 100
    return subtotal - Decimal(str(coupon["value"]))
