# -*- coding: utf-8 -*-
from __future__ import annotations

import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.db import Base, make_engine
from app.matching import normalize_title
from app.models import Product


@pytest.fixture()
def session() -> Session:
    engine = make_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    db = factory()
    try:
        yield db
    finally:
        db.close()
        engine.dispose()


@pytest.fixture()
def iphone13(session: Session) -> Product:
    product = Product(
        catalog_key="iphone-13-128",
        name="Apple iPhone 13 128GB",
        normalized=normalize_title("Apple iPhone 13 128GB"),
        model_key="iphone 13",
        category="iphone",
        storage_gb=128,
        is_active=True,
    )
    session.add(product)
    session.commit()
    return product


@pytest.fixture()
def iphone16(session: Session) -> Product:
    product = Product(
        catalog_key="iphone-16-128",
        name="Apple iPhone 16 128GB",
        normalized=normalize_title("Apple iPhone 16 128GB"),
        model_key="iphone 16",
        category="iphone",
        storage_gb=128,
        is_active=True,
    )
    session.add(product)
    session.commit()
    return product


@pytest.fixture()
def galaxy_s24(session: Session) -> Product:
    product = Product(
        catalog_key="galaxy-s24-256",
        name="Samsung Galaxy S24 256GB",
        normalized=normalize_title("Samsung Galaxy S24 256GB"),
        model_key="galaxy s24",
        category="phone",
        storage_gb=256,
        is_active=True,
    )
    session.add(product)
    session.commit()
    return product


@pytest.fixture()
def watch9(session: Session) -> Product:
    product = Product(
        catalog_key="apple-watch-series-9-41",
        name="Apple Watch Series 9 41mm",
        normalized=normalize_title("Apple Watch Series 9 41mm"),
        model_key="apple watch series 9",
        category="smartwatch",
        is_active=True,
    )
    session.add(product)
    session.commit()
    return product
