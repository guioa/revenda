# -*- coding: utf-8 -*-
from sqlalchemy import select

from app.catalog import CATALOG, add_custom_product, catalog_summary, set_target, sync_catalog
from app.models import Product, WatchItem


def test_catalog_has_31_unique_items():
    assert len(CATALOG) == 31
    assert len({item.key for item in CATALOG}) == 31
    assert set(catalog_summary()) == {"iphone", "phone", "smartwatch", "headphone"}


def test_sync_catalog_is_idempotent(session):
    assert sync_catalog(session) == 31
    session.commit()
    assert len(session.scalars(select(Product)).all()) == 31
    assert len(session.scalars(select(WatchItem)).all()) == 31
    sync_catalog(session)
    session.commit()
    assert len(session.scalars(select(Product)).all()) == 31
    assert len(session.scalars(select(WatchItem)).all()) == 31


def test_add_custom_product_and_target(session):
    product = add_custom_product(
        session,
        "iphone 16 pro max 512gb",
        category="iphone",
        target_price=7000,
    )
    session.commit()
    assert product.model_key == "iphone 16 pro max"
    assert product.storage_gb == 512
    assert product.target_price == 7000
    watch = session.scalars(select(WatchItem).where(WatchItem.product_id == product.id)).one()
    assert watch.query == "iphone 16 pro max 512gb"

    updated = set_target(session, str(product.id), 6500)
    assert float(updated.target_price) == 6500
