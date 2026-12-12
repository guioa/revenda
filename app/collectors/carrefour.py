# -*- coding: utf-8 -*-
"""Coletor Carrefour — VTEX Intelligent Search (JSON público)."""
from __future__ import annotations

from urllib.parse import quote

from ..pricing import to_decimal
from .base import Offer, StoreAdapter, StoreError, price_from


def offers_from_carrefour_json(data: dict, limit: int = 30) -> list[Offer]:
    products = data.get("products") or []
    offers: list[Offer] = []
    for product in products:
        if not isinstance(product, dict):
            continue
        link = product.get("link") or ""
        url = link if link.startswith("http") else f"https://www.carrefour.com.br{link}"
        product_name = product.get("productName") or product.get("productTitle") or ""
        description = product.get("description") or ""
        for item in product.get("items") or []:
            if not isinstance(item, dict):
                continue
            best = _best_seller(item)
            if best is None:
                continue
            seller, offer_data = best
            price = price_from(offer_data.get("Price")) or price_from(
                offer_data.get("PriceWithoutDiscount")
            )
            if price is None or price <= 0:
                continue
            list_price = price_from(offer_data.get("ListPrice"))
            if list_price is not None and list_price <= price:
                list_price = None
            images = item.get("images") or []
            image_url = images[0].get("imageUrl") if images and isinstance(images[0], dict) else None
            item_name = item.get("nameComplete") or item.get("name") or product_name
            offers.append(
                Offer(
                    store="carrefour",
                    title=item_name,
                    url=url,
                    price=price,
                    store_sku=str(item.get("itemId") or product.get("productReference") or url),
                    list_price=list_price,
                    ean=item.get("ean") or None,
                    available=int(offer_data.get("AvailableQuantity") or 0) > 0,
                    image_url=image_url,
                    seller=seller.get("sellerName") or None,
                    condition=_condition_from(f"{item_name} {product_name} {description}"),
                    extra={
                        "seller_id": seller.get("sellerId"),
                        "available_quantity": offer_data.get("AvailableQuantity"),
                    },
                )
            )
            if len(offers) >= limit:
                return offers
    return offers


def _best_seller(item: dict) -> tuple[dict, dict] | None:
    candidates = []
    for seller in item.get("sellers") or []:
        if not isinstance(seller, dict):
            continue
        data = seller.get("commertialOffer") or {}
        price = price_from(data.get("Price")) or 0
        quantity = int(data.get("AvailableQuantity") or 0)
        if price and (quantity > 0 or not candidates):
            candidates.append((quantity, -float(price), seller, data))
    if not candidates:
        return None
    candidates.sort(key=lambda row: (row[0] > 0, row[1]), reverse=True)
    _, _, seller, data = candidates[0]
    return seller, data


def _condition_from(text: str) -> str:
    low = (text or "").lower()
    if "vitrine" in low or "mostruario" in low or "open box" in low or "mostruário" in low:
        return "openbox"
    if "recondicionado" in low or "refurbished" in low:
        return "refurbished"
    if "usado" in low or "semi novo" in low or "seminovo" in low:
        return "used"
    if "lacrado" in low or "novo" in low:
        return "new"
    return "unknown"


class CarrefourAdapter(StoreAdapter):
    name = "carrefour"
    label = "Carrefour"

    def search(self, query: str, limit: int = 30, **kwargs) -> list[Offer]:
        url = (
            "https://www.carrefour.com.br/api/io/_v/api/intelligent-search/"
            f"product_search/?query={quote(query)}&count={max(1, min(limit, 50))}"
        )
        response = self.get(url)
        try:
            data = response.json()
        except Exception as exc:  # noqa: BLE001
            raise StoreError(f"Carrefour: resposta não é JSON ({exc})") from exc
        return offers_from_carrefour_json(data, limit=limit)
