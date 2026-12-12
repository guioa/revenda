# -*- coding: utf-8 -*-
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

from app.alerts import detect_rules, dispatch_pending, save_alert
from app.config import settings as default_settings
from app.market import HistoricalLow, MarketStats
from app.models import Listing, PriceSnapshot, Product, utcnow
from app.telegram import TelegramClient, format_alert_message


def _product(session):
    product = Product(
        name="Apple iPhone 13 128GB",
        normalized="apple iphone 13 128gb",
        model_key="iphone 13",
        category="iphone",
        storage_gb=128,
        is_active=True,
    )
    session.add(product)
    session.commit()
    return product


def _snapshot(session, product, total=800, store="kabum"):
    listing = Listing(
        product_id=product.id,
        store=store,
        store_sku=f"sku-{store}",
        title="Apple iPhone 13 128GB",
        url="https://example.com/p/1",
        seller="KaBuM!",
        condition="new",
        available=True,
    )
    session.add(listing)
    session.flush()
    snapshot = PriceSnapshot(
        listing_id=listing.id,
        product_id=product.id,
        price=total,
        total=total,
        available=True,
    )
    session.add(snapshot)
    session.commit()
    return listing, snapshot


def _stats(median=1000, count=5, stores=3):
    return MarketStats(
        product_id=1,
        median=median,
        minimum=700,
        maximum=1200,
        count=count,
        stores=stores,
    )


def _decision(label="abaixo da mediana", discount=0.2):
    return SimpleNamespace(rule="below_market", reference=1000.0, discount=discount, label=label)


def _investigation(verdict="legit", score=12):
    signal = SimpleNamespace(
        code="clearance",
        label="liquidação anunciada",
        detail="",
        risk=-4,
        explains=True,
    )
    return SimpleNamespace(
        verdict=verdict,
        score=score,
        signals=[signal],
        reasons=["liquidação anunciada"],
        headline="Preço explicado",
    )


def test_detect_below_market(session):
    product = _product(session)
    _, snapshot = _snapshot(session, product, total=800)
    decisions = detect_rules(product, snapshot, _stats())
    assert decisions
    assert decisions[0].rule == "below_market"
    assert decisions[0].discount == 0.2


def test_no_alert_with_small_discount(session):
    product = _product(session)
    _, snapshot = _snapshot(session, product, total=900)
    assert detect_rules(product, snapshot, _stats(median=1000)) == []


def test_no_alert_without_market(session):
    product = _product(session)
    _, snapshot = _snapshot(session, product, total=500)
    stats = _stats(median=1000, count=2, stores=1)
    assert detect_rules(product, snapshot, stats) == []


def test_market_thresholds_are_configurable(session):
    product = _product(session)
    _, snapshot = _snapshot(session, product, total=700)
    stats = _stats(median=1000, count=3, stores=2)
    strict = replace(
        default_settings,
        min_offers_for_market=4,
        min_stores_for_market=3,
    )
    assert detect_rules(product, snapshot, stats, settings=strict) == []
    assert detect_rules(product, snapshot, stats)  # padrão 3/2


def test_historical_low_rule(session):
    product = _product(session)
    _, snapshot = _snapshot(session, product, total=600)
    hist = HistoricalLow(minimum=1000, count=8, first_at="2026-01-01T00:00", span_hours=240)
    decisions = detect_rules(product, snapshot, _stats(median=1000), hist)
    assert any(d.rule == "historical_low" for d in decisions)


def test_save_alert_and_cooldown(session):
    product = _product(session)
    listing, snapshot = _snapshot(session, product, total=800)
    alert = save_alert(
        session,
        product=product,
        listing=listing,
        snapshot=snapshot,
        stats=_stats(),
        decision=_decision(),
        investigation=_investigation(),
    )
    session.commit()
    assert alert is not None
    assert alert.status == "pending"
    assert "iPhone 13" in alert.message

    listing2, snapshot2 = _snapshot(session, product, total=790, store="carrefour")
    second = save_alert(
        session,
        product=product,
        listing=listing2,
        snapshot=snapshot2,
        stats=_stats(),
        decision=_decision(),
        investigation=_investigation(),
    )
    assert second is None


def test_blocked_alert_does_not_block_legit_one(session):
    product = _product(session)
    listing, snapshot = _snapshot(session, product, total=800)
    blocked = save_alert(
        session,
        product=product,
        listing=listing,
        snapshot=snapshot,
        stats=_stats(),
        decision=_decision(),
        investigation=_investigation(verdict="avoid", score=80),
    )
    session.commit()
    assert blocked is not None and blocked.status == "blocked"

    listing2, snapshot2 = _snapshot(session, product, total=790, store="carrefour")
    legit = save_alert(
        session,
        product=product,
        listing=listing2,
        snapshot=snapshot2,
        stats=_stats(),
        decision=_decision(),
        investigation=_investigation(verdict="legit", score=10),
    )
    session.commit()
    assert legit is not None and legit.status == "pending"


def test_dispatch_without_client_returns_reason(session):
    result = dispatch_pending(session, client=TelegramClient(token="", chat_id=""))
    assert result["reason"]


def test_format_message_contains_reason_and_link():
    product = SimpleNamespace(name="Apple iPhone 13 128GB")
    listing = SimpleNamespace(
        store="kabum",
        seller="KaBuM!",
        condition="new",
        url="https://example.com/p?a=1&b=2",
    )
    snapshot = SimpleNamespace(total=3400, price=3400, shipping=None, coupon_discount=0, tax=0)
    text = format_alert_message(
        product=product,
        listing=listing,
        snapshot=snapshot,
        stats=_stats(median=4000),
        decision=_decision(label="abaixo da mediana", discount=0.15),
        investigation=_investigation(),
    )
    assert "preço explicado" in text.lower()
    assert "liquidação" in text
    assert "https://example.com/p?a=1&amp;b=2" in text
    assert "Frete" not in text or "frete" in text


def test_median_percentage_uses_median_not_rule_discount():
    product = SimpleNamespace(name="Apple iPhone 13 128GB")
    listing = SimpleNamespace(
        store="kabum",
        seller="KaBuM!",
        condition="new",
        url="https://example.com/p",
    )
    snapshot = SimpleNamespace(total=3400, price=3400, shipping=None, coupon_discount=0, tax=0)
    text = format_alert_message(
        product=product,
        listing=listing,
        snapshot=snapshot,
        stats=_stats(median=4000),
        # Regra de mínimo histórico: 30% abaixo de outra referência.
        decision=_decision(label="novo mínimo histórico", discount=0.30),
        investigation=_investigation(),
    )
    assert "15% abaixo" in text
    assert "30% abaixo" not in text
