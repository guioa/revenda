# -*- coding: utf-8 -*-
"""Coletor AliExpress — HTML com JSON ``itemList`` embutido."""
from __future__ import annotations

import json
import re
from urllib.parse import quote

from ..pricing import to_decimal
from .base import Offer, StoreAdapter, StoreBlocked, StoreError, price_from


def extract_json_object(text: str, start: int) -> str | None:
    """Extrai um objeto JSON balanceado, respeitando strings e escapes."""
    if start < 0 or start >= len(text) or text[start] != "{":
        return None
    depth = 0
    in_string = False
    escaped = False
    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
        else:
            if char == '"':
                in_string = True
            elif char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    return text[start : index + 1]
    return None


def item_list_from_html(html: str) -> list[dict]:
    marker = html.find('"itemList"')
    if marker < 0:
        marker = html.find("'itemList'")
    if marker < 0:
        low = html.lower()
        if "punish" in low or "x5secdata" in low or "captcha" in low:
            raise StoreBlocked(
                "AliExpress: bloqueio anti-bot temporário (captcha); tente mais tarde"
            )
        raise StoreError("AliExpress: itemList não encontrado")
    brace = html.find("{", marker)
    raw = extract_json_object(html, brace)
    if not raw:
        raise StoreError("AliExpress: JSON itemList truncado")
    try:
        obj = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise StoreError(f"AliExpress: JSON inválido ({exc})") from exc
    content = obj.get("content")
    if content is None and isinstance(obj.get("itemList"), dict):
        content = obj["itemList"].get("content")
    return content or []


def offers_from_aliexpress_html(html: str, limit: int = 30) -> list[Offer]:
    offers: list[Offer] = []
    for item in item_list_from_html(html):
        if not isinstance(item, dict):
            continue
        product_id = str(item.get("productId") or "")
        if not product_id:
            continue
        prices = item.get("prices") or {}
        sale = prices.get("salePrice") or {}
        price = price_from(sale.get("minPrice")) or price_from(
            sale.get("formattedPrice")
        )
        if price is None or price <= 0:
            continue
        title_data = item.get("title") or {}
        title = (
            title_data.get("displayTitle")
            or title_data.get("seoTitle")
            or item.get("title")
            or ""
        )
        image = (item.get("image") or {}).get("imgUrl") or ""
        if image.startswith("//"):
            image = "https:" + image
        elif image.startswith("/"):
            image = "https:" + image
        free_shipping = _has_free_shipping(item)
        rating = (item.get("evaluation") or {}).get("starRating")
        sales = (item.get("trade") or {}).get("realTradeCount")
        original = prices.get("originalPrice") or prices.get("skuPrice") or {}
        list_price = price_from(original.get("minPrice")) if isinstance(original, dict) else None
        if list_price is not None and list_price <= price:
            list_price = None
        offers.append(
            Offer(
                store="aliexpress",
                title=title,
                url=f"https://pt.aliexpress.com/item/{product_id}.html",
                price=price,
                store_sku=product_id,
                list_price=list_price,
                available=True,
                shipping=to_decimal(0) if free_shipping else None,
                image_url=image or None,
                condition=_condition_from(title),
                extra={
                    "rating": rating,
                    "sales": _as_int(sales),
                    "free_shipping": free_shipping,
                    "international": True,
                },
            )
        )
        if len(offers) >= limit:
            break
    return offers


def _has_free_shipping(item: dict) -> bool:
    for point in item.get("sellingPoints") or []:
        source = str(point.get("source") or "").lower()
        if "free_shipping" in source:
            return True
        for material in point.get("materials") or []:
            value = str(material.get("value") or "").lower()
            if "frete gr" in value or "free shipping" in value:
                return True
    return False


def _as_int(value) -> int | None:
    if value is None:
        return None
    match = re.search(r"\d+", str(value).replace(".", ""))
    return int(match.group()) if match else None


def _condition_from(title: str) -> str:
    low = (title or "").lower()
    if "usado" in low or "seminovo" in low:
        return "used"
    if "recondicionado" in low or "refurbished" in low:
        return "refurbished"
    if "novo" in low or "lacrado" in low:
        return "new"
    return "unknown"


class AliExpressAdapter(StoreAdapter):
    name = "aliexpress"
    label = "AliExpress"

    def search(self, query: str, limit: int = 30, **kwargs) -> list[Offer]:
        slug = quote(query.strip().replace(" ", "-"))
        url = f"https://pt.aliexpress.com/w/wholesale-{slug}.html"
        response = self.get(url)
        return offers_from_aliexpress_html(response.text, limit=limit)
