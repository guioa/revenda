# -*- coding: utf-8 -*-
from types import SimpleNamespace

from app.investigation import investigate


def make_listing(title="iPhone 13 128GB", condition="new", seller="Amazon", store="buscape"):
    return SimpleNamespace(
        title=title,
        condition=condition,
        seller=seller,
        store=store,
        extra={},
        url="https://example.com/p/1",
    )


def make_snapshot(total=3000):
    return SimpleNamespace(total=total, price=total)


def make_stats(median=4000):
    return SimpleNamespace(median=median, count=5, stores=3)


def test_used_no_warranty_is_suspicious():
    result = investigate(
        product=SimpleNamespace(name="Apple iPhone 13 128GB"),
        listing=make_listing("iPhone 13 128GB Usado - sem garantia - sem nota fiscal", condition="used"),
        snapshot=make_snapshot(2200),
        stats=make_stats(),
    )
    assert result.verdict == "avoid"
    assert result.score >= 55
    assert any("usado" in reason for reason in result.reasons)
    assert any("garantia" in reason for reason in result.reasons)


def test_clearance_trusted_seller_is_legit():
    result = investigate(
        product=SimpleNamespace(name="Apple iPhone 13 128GB"),
        listing=make_listing("iPhone 13 128GB - Liquidação - Últimas unidades"),
        snapshot=make_snapshot(3400),
        stats=make_stats(),
    )
    assert result.verdict == "legit"
    assert any("liquida" in reason for reason in result.reasons)
    assert result.headline.startswith("Preço explicado")


def test_extreme_price_without_reason_is_blocked():
    result = investigate(
        product=SimpleNamespace(name="Apple iPhone 13 128GB"),
        listing=make_listing("iPhone 13 128GB"),
        snapshot=make_snapshot(1400),
        stats=make_stats(),
    )
    assert result.verdict == "avoid"
    assert any("piso" in reason for reason in result.reasons)
    assert any("motivo" in reason for reason in result.reasons)


def test_imported_is_attention():
    result = investigate(
        product=SimpleNamespace(name="Apple iPhone 13 128GB"),
        listing=make_listing("iPhone 13 128GB Original Global", seller=None, store="aliexpress"),
        snapshot=make_snapshot(3000),
        stats=make_stats(),
    )
    assert result.verdict in {"attention", "legit"}
    assert any("internacional" in reason for reason in result.reasons)


def test_page_text_adds_signals():
    result = investigate(
        product=SimpleNamespace(name="Apple iPhone 13 128GB"),
        listing=make_listing("iPhone 13 128GB"),
        snapshot=make_snapshot(3200),
        stats=make_stats(),
        page_text="Aparelho usado, sem garantia e sem nota fiscal. Tela em bom estado.",
        deep_checked=True,
    )
    assert result.deep_checked is True
    assert result.verdict == "avoid"
    assert any("nota fiscal" in reason for reason in result.reasons)


def test_warranty_and_invoice_do_not_explain_huge_discount():
    result = investigate(
        product=SimpleNamespace(name="Apple iPhone 13 128GB"),
        listing=make_listing("iPhone 13 128GB"),
        snapshot=make_snapshot(3000),
        stats=make_stats(median=6000),
        page_text="Aparelho novo, com nota fiscal e garantia de 12 meses.",
        deep_checked=True,
    )
    assert any("motivo do desconto" in reason for reason in result.reasons)
    assert "nota fiscal informada" in result.reasons
    assert "nota fiscal informada" not in result.explanations


def test_thin_market_is_flagged():
    result = investigate(
        product=SimpleNamespace(name="Apple iPhone 14 128GB"),
        listing=make_listing("iPhone 14 128GB", seller="Amazon"),
        snapshot=make_snapshot(2829),
        stats=SimpleNamespace(median=4449, count=3, stores=2),
    )
    assert any("poucas ofertas" in reason for reason in result.reasons)
    assert result.verdict in {"attention", "avoid"}


def test_coupon_is_explanation():
    result = investigate(
        product=SimpleNamespace(name="Apple iPhone 13 128GB"),
        listing=make_listing("iPhone 13 128GB no Pix com cupom"),
        snapshot=make_snapshot(3500),
        stats=make_stats(),
    )
    assert any("cupom" in reason for reason in result.reasons)
    assert result.verdict in {"legit", "attention"}
