from decimal import Decimal

from cart import Cart
from pricing import round_money


def test_total_without_coupon():
    cart = Cart()
    cart.add("mug", "19.99", 2)
    cart.add("sticker", "5.00")
    assert cart.total() == Decimal("48.58")


def test_new_carts_do_not_share_items():
    first = Cart()
    first.add("mug", "19.99")
    second = Cart()
    assert second.subtotal() == Decimal("0")


def test_round_money_rounds_half_up():
    assert round_money(Decimal("2.675")) == Decimal("2.68")
    assert round_money(Decimal("1.005")) == Decimal("1.01")


def test_percent_coupon():
    cart = Cart()
    cart.add("keyboard", "100.00")
    assert cart.total({"type": "percent", "value": 10}) == Decimal("97.20")


def test_fixed_coupon_comes_off_before_tax():
    cart = Cart()
    cart.add("keyboard", "100.00")
    assert cart.total({"type": "fixed", "value": "10.00"}) == Decimal("97.20")


def test_coupon_never_takes_the_total_below_zero():
    cart = Cart()
    cart.add("sticker", "3.00")
    assert cart.total({"type": "fixed", "value": "5.00"}) == Decimal("0.00")
