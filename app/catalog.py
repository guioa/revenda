# -*- coding: utf-8 -*-
"""Catálogo curado de buscas para revenda.

31 produtos divididos em iPhone, celular, relógio digital e fone. O catálogo
não é uma lista de "ofertas": é a lista de produtos que o monitor persegue.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from .matching import normalize_title, storage_values
from .models import Product, WatchItem


@dataclass(frozen=True)
class CatalogItem:
    key: str
    name: str
    category: str
    query: str
    model_key: str
    storage_gb: int | None = None
    target_price: float | None = None


CATALOG: tuple[CatalogItem, ...] = (
    # iPhones
    CatalogItem("iphone-13-128", "Apple iPhone 13 128GB", "iphone", "iphone 13 128gb", "iphone 13", 128),
    CatalogItem("iphone-13-pro-max-256", "Apple iPhone 13 Pro Max 256GB", "iphone", "iphone 13 pro max 256gb", "iphone 13 pro max", 256),
    CatalogItem("iphone-14-128", "Apple iPhone 14 128GB", "iphone", "iphone 14 128gb", "iphone 14", 128),
    CatalogItem("iphone-14-pro-256", "Apple iPhone 14 Pro 256GB", "iphone", "iphone 14 pro 256gb", "iphone 14 pro", 256),
    CatalogItem("iphone-15-128", "Apple iPhone 15 128GB", "iphone", "iphone 15 128gb", "iphone 15", 128),
    CatalogItem("iphone-15-pro-256", "Apple iPhone 15 Pro 256GB", "iphone", "iphone 15 pro 256gb", "iphone 15 pro", 256),
    CatalogItem("iphone-16-128", "Apple iPhone 16 128GB", "iphone", "iphone 16 128gb", "iphone 16", 128),
    CatalogItem("iphone-16-pro-256", "Apple iPhone 16 Pro 256GB", "iphone", "iphone 16 pro 256gb", "iphone 16 pro", 256),
    # Celulares
    CatalogItem("galaxy-s24-256", "Samsung Galaxy S24 256GB", "phone", "galaxy s24 256gb", "galaxy s24", 256),
    CatalogItem("galaxy-s24-ultra-512", "Samsung Galaxy S24 Ultra 512GB", "phone", "galaxy s24 ultra 512gb", "galaxy s24 ultra", 512),
    CatalogItem("galaxy-s23-256", "Samsung Galaxy S23 256GB", "phone", "galaxy s23 256gb", "galaxy s23", 256),
    CatalogItem("moto-g84-256", "Motorola Moto G84 256GB", "phone", "moto g84 256gb", "moto g84", 256),
    CatalogItem("moto-g54-256", "Motorola Moto G54 256GB", "phone", "moto g54 256gb", "moto g54", 256),
    CatalogItem("redmi-note-13-pro-256", "Xiaomi Redmi Note 13 Pro 256GB", "phone", "redmi note 13 pro 256gb", "redmi note 13 pro", 256),
    CatalogItem("poco-x6-pro-512", "Xiaomi Poco X6 Pro 512GB", "phone", "poco x6 pro 512gb", "poco x6 pro", 512),
    CatalogItem("galaxy-a55-256", "Samsung Galaxy A55 256GB", "phone", "galaxy a55 256gb", "galaxy a55", 256),
    # Relógios digitais
    CatalogItem("apple-watch-se-2-40", "Apple Watch SE 2 40mm", "smartwatch", "apple watch se 2 40mm", "apple watch se 2"),
    CatalogItem("apple-watch-series-9-41", "Apple Watch Series 9 41mm", "smartwatch", "apple watch series 9 41mm", "apple watch series 9"),
    CatalogItem("apple-watch-series-10-42", "Apple Watch Series 10 42mm", "smartwatch", "apple watch series 10 42mm", "apple watch series 10"),
    CatalogItem("galaxy-watch-6-40", "Samsung Galaxy Watch 6 40mm", "smartwatch", "galaxy watch 6 40mm", "galaxy watch 6"),
    CatalogItem("galaxy-watch-7-44", "Samsung Galaxy Watch 7 44mm", "smartwatch", "galaxy watch 7 44mm", "galaxy watch 7"),
    CatalogItem("amazfit-gts-4", "Amazfit GTS 4", "smartwatch", "amazfit gts 4", "amazfit gts 4"),
    CatalogItem("garmin-forerunner-165", "Garmin Forerunner 165", "smartwatch", "garmin forerunner 165", "garmin forerunner 165"),
    # Fones
    CatalogItem("airpods-pro-2-usbc", "Apple AirPods Pro 2 USB-C", "headphone", "airpods pro 2 usb-c", "airpods pro 2"),
    CatalogItem("airpods-4", "Apple AirPods 4", "headphone", "airpods 4", "airpods 4"),
    CatalogItem("galaxy-buds-3-pro", "Samsung Galaxy Buds 3 Pro", "headphone", "galaxy buds 3 pro", "galaxy buds 3 pro"),
    CatalogItem("galaxy-buds-3", "Samsung Galaxy Buds 3", "headphone", "galaxy buds 3", "galaxy buds 3"),
    CatalogItem("jbl-tune-520bt", "JBL Tune 520BT", "headphone", "jbl tune 520bt", "jbl tune 520bt"),
    CatalogItem("sony-wh-1000xm5", "Sony WH-1000XM5", "headphone", "sony wh-1000xm5", "sony wh-1000xm5"),
    CatalogItem("qcy-t13", "QCY T13", "headphone", "qcy t13", "qcy t13"),
    CatalogItem("jbl-tune-770nc", "JBL Tune 770NC", "headphone", "jbl tune 770nc", "jbl tune 770nc"),
)

CATEGORIES = ("iphone", "phone", "smartwatch", "headphone")


def sync_catalog(session: Session, *, reset_targets: bool = False) -> int:
    """Cria/atualiza produtos e itens de monitoramento do catálogo."""
    count = 0
    for item in CATALOG:
        product = session.scalars(
            select(Product).where(Product.catalog_key == item.key)
        ).first()
        if product is None:
            product = Product(
                catalog_key=item.key,
                name=item.name,
                normalized=normalize_title(item.name),
                model_key=item.model_key,
                category=item.category,
                storage_gb=item.storage_gb,
                target_price=item.target_price,
                is_active=True,
            )
            session.add(product)
            session.flush()
        else:
            product.name = item.name
            product.normalized = normalize_title(item.name)
            product.model_key = item.model_key
            product.category = item.category
            product.storage_gb = item.storage_gb
            if reset_targets:
                product.target_price = item.target_price

        watch = session.scalars(
            select(WatchItem).where(
                WatchItem.product_id == product.id,
                WatchItem.query == item.query,
            )
        ).first()
        if watch is None:
            session.add(WatchItem(product_id=product.id, query=item.query, is_active=True))
        count += 1
    session.flush()
    return count


def add_custom_product(
    session: Session,
    query: str,
    *,
    category: str = "other",
    name: str | None = None,
    target_price: float | None = None,
    cep: str | None = None,
) -> Product:
    query = " ".join(query.split())
    model_key = _model_key_from_query(query)
    storage = storage_values(query)
    storage_gb = sorted(storage)[-1] if storage else None
    display_name = name or query.title()
    product = Product(
        catalog_key=None,
        name=display_name,
        normalized=normalize_title(display_name),
        model_key=model_key,
        category=category,
        storage_gb=storage_gb,
        target_price=target_price,
        is_active=True,
    )
    session.add(product)
    session.flush()
    session.add(WatchItem(product_id=product.id, query=query, cep=cep, is_active=True))
    session.flush()
    return product


def set_target(session: Session, identifier: str, target_price: float | None) -> Product | None:
    product = find_product(session, identifier)
    if product is None:
        return None
    product.target_price = target_price
    session.flush()
    return product


def find_product(session: Session, identifier: str) -> Product | None:
    if identifier.isdigit():
        product = session.get(Product, int(identifier))
        if product:
            return product
    return session.scalars(
        select(Product).where(Product.catalog_key == identifier)
    ).first()


def list_products(session: Session) -> list[Product]:
    return list(
        session.scalars(
            select(Product).where(Product.is_active.is_(True)).order_by(Product.category, Product.name)
        ).all()
    )


def _model_key_from_query(query: str) -> str:
    # Remove "128gb" e "128 gb" antes de montar a chave do modelo.
    normalized = re.sub(r"\b\d+\s*(?:gb|tb)\b", " ", normalize_title(query))
    words = [
        word
        for word in normalized.split()
        if word not in {"celular", "smartphone", "telefone", "fone", "de", "ouvido", "relogio", "digital", "smartwatch"}
        and not (word.endswith("gb") and word[:-2].isdigit())
    ]
    return " ".join(words[:6])


def catalog_summary() -> dict[str, int]:
    summary: dict[str, int] = {}
    for item in CATALOG:
        summary[item.category] = summary.get(item.category, 0) + 1
    return summary
