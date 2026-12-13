# -*- coding: utf-8 -*-
from __future__ import annotations

from dataclasses import replace
from decimal import Decimal

from sqlalchemy import select

from app.collectors.base import Offer
from app.config import settings as default_settings
from app.discovery import discover_new_products, parse_candidate
from app.models import Product, WatchItem
from app.telegram import format_status_message


def test_parse_iphone_with_ram_and_edition():
    candidate = parse_candidate("Apple iPhone 15 Pro Max 256GB 8GB RAM")
    assert candidate is not None
    assert candidate.name == "Apple iPhone 15 Pro Max 256GB"
    assert candidate.model_key == "iphone 15 pro max"
    assert candidate.storage_gb == 256
    assert candidate.category == "iphone"
    assert candidate.query == "iphone 15 pro max 256gb"


def test_parse_iphone_16e():
    candidate = parse_candidate("Apple iPhone 16e 128GB")
    assert candidate is not None
    assert candidate.name == "Apple iPhone 16e 128GB"
    assert candidate.model_key == "iphone 16e"


def test_parse_phones_common_models():
    assert parse_candidate("Samsung Galaxy S24 Ultra 512GB").name == (
        "Samsung Galaxy S24 Ultra 512GB"
    )
    assert parse_candidate("Smartphone Moto G84 5G 256GB 8GB RAM").name == (
        "Motorola Moto G84 256GB"
    )
    assert parse_candidate("Xiaomi Redmi Note 13 Pro 256GB").name == (
        "Xiaomi Redmi Note 13 Pro 256GB"
    )
    assert parse_candidate("Poco X6 Pro 512GB 12GB RAM").name == "Xiaomi Poco X6 Pro 512GB"


def test_parse_watch_and_headphones():
    watch = parse_candidate("Samsung Galaxy Watch 6 Classic 47mm Bluetooth")
    assert watch is not None
    assert watch.name == "Samsung Galaxy Watch 6 Classic 47mm"
    assert watch.category == "smartwatch"
    assert watch.query == "galaxy watch 6 classic 47mm"

    airpods = parse_candidate("Apple AirPods Pro 2 USB-C")
    assert airpods is not None
    assert airpods.name == "Apple AirPods Pro 2"
    assert airpods.category == "headphone"

    jbl = parse_candidate("Caixa de Som JBL Tune 520BT Bluetooth")
    assert jbl is not None
    assert jbl.name == "JBL Tune 520BT"

    sony = parse_candidate("Sony WH-1000XM5 Cancelamento de Ruído")
    assert sony is not None
    assert sony.name == "Sony WH-1000XM5"
    assert sony.model_key == "sony wh-1000xm5"


def test_rejects_accessories_ambiguous_and_used_parts():
    assert parse_candidate("Película Para Samsung Galaxy Watch 6 40mm") is None
    assert parse_candidate("Display iPhone 15 Pro Max 256GB") is None
    assert parse_candidate("iPhone 15 Pro Max") is None  # sem capacidade
    assert parse_candidate("iPhone 13 128GB/256GB") is None  # ambíguo
    assert parse_candidate("Capa para Poco X6 Pro 512GB") is None
    assert parse_candidate("Moto G84 256GB tela trincada") is None


class _FakeAdapter:
    label = "Loja"

    def __init__(self, name: str, seller: str, titles: list[str]):
        self.name = name
        self.seller = seller
        self.titles = titles

    def search(self, query: str, limit: int = 30, **kwargs):
        return [
            Offer(
                store=self.name,
                title=title,
                url=f"https://example.com/{self.name}/{index}",
                price=Decimal("2500"),
                store_sku=f"{self.name}-{index}",
                seller=self.seller,
                condition="new",
                available=True,
            )
            for index, title in enumerate(self.titles)
        ]


def _settings(**overrides):
    return replace(
        default_settings,
        discovery_enabled=True,
        discovery_interval_minutes=360,
        discovery_max_new=3,
        discovery_max_products=10,
        discovery_queries_per_run=1,
        **overrides,
    )


def test_discovery_adds_model_seen_by_two_sellers(session):
    adapters = [
        _FakeAdapter("kabum", "Loja A", ["Smartphone Moto G84 5G 256GB 8GB RAM"]),
        _FakeAdapter("buscape", "Loja B", ["Moto G84 256GB Grafite"]),
    ]
    report = discover_new_products(session, adapters=adapters, settings=_settings())
    assert report.added == ["Motorola Moto G84 256GB"]
    product = session.scalars(
        select(Product).where(Product.name == "Motorola Moto G84 256GB")
    ).first()
    assert product is not None
    assert product.catalog_key.startswith("auto-")
    watches = session.scalars(
        select(WatchItem).where(WatchItem.product_id == product.id)
    ).all()
    assert [watch.query for watch in watches] == ["moto g84 256gb"]


def test_discovery_skips_single_seller_and_existing(session):
    single = [
        _FakeAdapter("kabum", "Loja A", ["Smartphone Moto G84 5G 256GB 8GB RAM"]),
    ]
    assert discover_new_products(session, adapters=single, settings=_settings()).added == []

    # Mesmo produto já descoberto não entra de novo.
    adapters = [
        _FakeAdapter("kabum", "Loja A", ["Moto G84 256GB"]),
        _FakeAdapter("buscape", "Loja B", ["Moto G84 256GB"]),
    ]
    assert discover_new_products(session, adapters=adapters, settings=_settings()).added == [
        "Motorola Moto G84 256GB"
    ]
    assert (
        discover_new_products(session, adapters=adapters, settings=_settings()).added == []
    )


def test_status_message_says_nothing_found():
    text = format_status_message(
        items=4,
        offers_seen=290,
        new_offers=0,
        alerts_sent=0,
        alerts_blocked=1,
        discovered=[],
        errors=["AliExpress: captcha"],
    )
    assert "rodada concluída" in text
    assert "Nenhuma oportunidade" in text
    assert "290" in text
