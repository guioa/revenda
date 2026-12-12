# -*- coding: utf-8 -*-
from datetime import timedelta

from app.collection import latest_offers
from app.market import historical_low, market_stats
from app.models import Listing, PriceSnapshot, Product, utcnow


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


def _add(session, product, store, total, seller=None, when=None, condition="new"):
    listing = Listing(
        product_id=product.id,
        store=store,
        store_sku=f"{store}-{total}-{seller}-{when}",
        title="Apple iPhone 13 128GB",
        url="https://example.com",
        seller=seller,
        condition=condition,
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
        captured_at=when or utcnow(),
    )
    session.add(snapshot)
    session.commit()
    return listing, snapshot


def test_market_median(session):
    product = _product(session)
    _add(session, product, "kabum", 1000)
    _add(session, product, "carrefour", 1200)
    _add(session, product, "buscape", 1100)
    stats = market_stats(session, product.id)
    assert stats.count == 3
    assert stats.stores == 3
    assert stats.median == 1100
    assert stats.minimum == 1000
    assert stats.has_market is True


def test_aggregator_duplicates_are_deduped(session):
    product = _product(session)
    _add(session, product, "buscape", 1000, seller="Amazon")
    _add(session, product, "zoom", 1000, seller="Amazon")
    _add(session, product, "kabum", 1200, seller="KaBuM!")
    stats = market_stats(session, product.id)
    assert stats.count == 2
    assert stats.stores == 2


def test_used_is_excluded_from_new_market(session):
    product = _product(session)
    _add(session, product, "kabum", 3000)
    _add(session, product, "carrefour", 3100)
    _add(session, product, "buscape", 1500, condition="used")
    stats = market_stats(session, product.id, condition="new")
    assert stats.count == 2
    assert stats.minimum == 3000


def test_latest_offers_uses_latest_snapshot_per_listing(session):
    product = _product(session)
    listing = Listing(
        product_id=product.id,
        store="kabum",
        store_sku="same-listing",
        title="Apple iPhone 13 128GB",
        url="https://example.com",
        seller="KaBuM!",
        condition="new",
        available=True,
    )
    other = Listing(
        product_id=product.id,
        store="carrefour",
        store_sku="other-listing",
        title="Apple iPhone 13 128GB",
        url="https://example.com/2",
        seller="Carrefour",
        condition="new",
        available=True,
    )
    session.add_all([listing, other])
    session.flush()
    base = utcnow() - timedelta(hours=2)
    session.add_all(
        [
            PriceSnapshot(
                listing_id=listing.id,
                product_id=product.id,
                price=1200,
                total=1200,
                available=True,
                captured_at=base,
            ),
            PriceSnapshot(
                listing_id=listing.id,
                product_id=product.id,
                price=1000,
                total=1000,
                available=True,
                captured_at=base + timedelta(hours=1),
            ),
            PriceSnapshot(
                listing_id=other.id,
                product_id=product.id,
                price=1100,
                total=1100,
                available=True,
                captured_at=base + timedelta(minutes=30),
            ),
        ]
    )
    session.commit()

    offers = latest_offers(session, limit=10)
    assert len(offers) == 2
    totals = {(offer["store"], offer["total"]) for offer in offers}
    assert ("kabum", 1000.0) in totals
    assert ("carrefour", 1100.0) in totals


def test_historical_low(session):
    product = _product(session)
    base = utcnow() - timedelta(days=5)
    for index, total in enumerate([1200, 1100, 1000, 950, 900]):
        _add(session, product, "kabum", total, when=base + timedelta(days=index))
    listing, current = _add(session, product, "kabum", 700)
    hist = historical_low(session, product.id, before_snapshot_id=current.id)
    assert hist.count == 5
    assert hist.minimum == 900
    assert hist.span_hours >= 24
