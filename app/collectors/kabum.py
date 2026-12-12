# -*- coding: utf-8 -*-
"""Coletor KaBuM! — HTML + __NEXT_DATA__ (funciona sem cookies)."""
from __future__ import annotations

import json
from decimal import Decimal
from urllib.parse import quote

from bs4 import BeautifulSoup

from ..pricing import to_decimal
from .base import Offer, StoreAdapter, StoreError, price_from


def next_data_from_html(html: str) -> dict:
    soup = BeautifulSoup(html, "lxml")
    script = soup.find("script", id="__NEXT_DATA__")
    if not script or not script.string:
        raise StoreError("KaBuM: __NEXT_DATA__ não encontrado")
    try:
        return json.loads(script.string)
    except json.JSONDecodeError as exc:
        raise StoreError(f"KaBuM: JSON inválido ({exc})") from exc


def _load_page_data(payload: dict) -> dict:
    page_props = payload.get("props", {}).get("pageProps", {})
    data = page_props.get("data")
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except json.JSONDecodeError:
            return {}
    return data if isinstance(data, dict) else {}


def offers_from_kabum_html(html: str, limit: int = 30) -> list[Offer]:
    payload = next_data_from_html(html)
    data = _load_page_data(payload)
    catalog = data.get("catalogServer", {}) if isinstance(data, dict) else {}
    items = catalog.get("data") or []
    offers: list[Offer] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        price = price_from(item.get("priceWithDiscount")) or price_from(item.get("price"))
        if price is None or price <= 0:
            continue
        code = item.get("code") or item.get("offerIdMarketplace")
        friendly = item.get("friendlyName") or ""
        url = item.get("externalUrl") or ""
        if not url:
            url = f"https://www.kabum.com.br/produto/{code}/{friendly}"
        old_price = price_from(item.get("oldPrice"))
        if old_price is not None and old_price <= price:
            old_price = None
        thumbnail = item.get("thumbnail") or item.get("image")
        images = item.get("images") or []
        if not thumbnail and images:
            thumbnail = images[0]
        seller = item.get("sellerName") or None
        description = item.get("description") or ""
        offers.append(
            Offer(
                store="kabum",
                title=item.get("name") or "",
                url=url,
                price=price,
                store_sku=str(code or url),
                list_price=old_price,
                available=bool(item.get("available", True)),
                image_url=thumbnail,
                seller=seller,
                condition=_condition_from(item.get("name", ""), description),
                extra={
                    "seller_id": item.get("sellerId"),
                    "rating": item.get("averageRating"),
                    "rating_count": item.get("ratingCount"),
                    "warranty": item.get("warranty"),
                    "description": _short_description(description),
                },
            )
        )
        if len(offers) >= limit:
            break
    return offers


def _short_description(html: str) -> str:
    if not html:
        return ""
    text = BeautifulSoup(html, "lxml").get_text(" ", strip=True)
    return text[:1200]


def _condition_from(title: str, description: str = "") -> str:
    text = f"{title} {description}".lower()
    if "usado" in text or "semi novo" in text or "seminovo" in text:
        return "used"
    if "recondicionado" in text or "refurbished" in text:
        return "refurbished"
    if "vitrine" in text or "mostruario" in text or "open box" in text:
        return "openbox"
    if "lacrado" in text or "novo" in text:
        return "new"
    return "unknown"


class KabumAdapter(StoreAdapter):
    name = "kabum"
    label = "KaBuM!"

    def search(self, query: str, limit: int = 30, **kwargs) -> list[Offer]:
        url = f"https://www.kabum.com.br/busca/{quote(query)}"
        response = self.get(url)
        return offers_from_kabum_html(response.text, limit=limit)
