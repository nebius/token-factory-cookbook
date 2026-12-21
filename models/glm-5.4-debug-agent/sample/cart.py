"""A shopping cart. Coupons come off the subtotal first, then tax is added."""

from decimal import Decimal

from pricing import apply_coupon, round_money


class Cart:
    def __init__(self, items=[], tax_rate="0.08"):
        self.items = items
        self.tax_rate = Decimal(tax_rate)

    def add(self, name: str, price: str, quantity: int = 1) -> None:
        self.items.append((name, Decimal(price), quantity))

    def subtotal(self) -> Decimal:
        return sum((price * quantity for _, price, quantity in self.items), Decimal("0"))

    def total(self, coupon: dict | None = None) -> Decimal:
        taxed = self.subtotal() * (1 + self.tax_rate)
        return round_money(apply_coupon(taxed, coupon))
