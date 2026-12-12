# -*- coding: utf-8 -*-
from decimal import Decimal

from app.pricing import (
    compute_total,
    discount_pct,
    estimate_import_tax,
    money,
    parse_brl,
)


def test_parse_brl_formats():
    assert parse_brl("R$ 1.234,56") == Decimal("1234.56")
    assert parse_brl("R$ 3.299") == Decimal("3299.00")
    assert parse_brl("3299.00") == Decimal("3299.00")
    assert parse_brl("3.299,00") == Decimal("3299.00")
    assert parse_brl(3299) == Decimal("3299.00")
    assert parse_brl("12x de R$ 299,00") == Decimal("299.00")
    assert parse_brl("") is None
    assert parse_brl(None) is None


def test_compute_total():
    assert compute_total(3000) == Decimal("3000.00")
    assert compute_total(3000, coupon_discount=200, shipping=50, tax=10) == Decimal("2860.00")
    assert compute_total(3000, shipping=None) == Decimal("3000.00")


def test_import_tax_national_is_zero():
    tax, detail = estimate_import_tax(2000, "kabum")
    assert tax == Decimal("0.00")
    assert detail["applied"] is False


def test_import_tax_international():
    tax, detail = estimate_import_tax(2000, "aliexpress")
    assert tax > 0
    assert detail["applied"] is True
    assert detail["import_tax"] > 0
    assert detail["icms"] > 0


def test_discount_pct_and_money():
    assert discount_pct(800, 1000) == 0.2
    assert discount_pct(1000, 800) == -0.25
    assert discount_pct(None, 1000) is None
    assert money(1234.5) == "R$ 1.234,50"
    assert money(None) == "—"
