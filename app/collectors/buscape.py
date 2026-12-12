# -*- coding: utf-8 -*-
"""Coletores Buscapé e Zoom (mesma plataforma Mosaico).

O preço exibido é o menor entre as lojas que vendem o produto. O vendedor
real vem em ``bestOffer.merchantName``; usamos ``seller`` para guardá-lo.
"""
from __future__ import annotations

import json
from urllib.parse import quote

from bs4 import BeautifulSoup

from .base import Offer, StoreAdapter, StoreError, price_from


def offers_from_mosaico_html(
    html: str, *, source: str, base_url: str, limit: int = 30
) -> list[Offer]:
    soup = BeautifulSoup(html, "lxml")
    script = soup.find("script", id="__NEXT_DATA__")
    if not script or not script.string:
        raise StoreError(f"{source}: __NEXT_DATA__ não encontrado")
    try:
        payload = json.loads(script.string)
    except json.JSONDecodeError as exc:
        raise StoreError(f"{source}: JSON inválido ({exc})") from exc
    state = payload.get("props", {}).get("initialReduxState", {})
    hits = state.get("hits", {}).get("hits") or []
    offers: list[Offer] = []
    for hit in hits:
        if not isinstance(hit, dict):
            continue
        price = price_from(hit.get("price"))
        if price is None or price <= 0:
            continue
        title = hit.get("name") or hit.get("shortName") or ""
        path = hit.get("url") or ""
        declared_available = hit.get("available")
        if declared_available is None:
            declared_available = hit.get("inStock")
        available = True if declared_available is None else bool(declared_available)
        if path and not path.startswith("http"):
            path = base_url.rstrip("/") + "/" + path.lstrip("/")
        seller = (hit.get("bestOffer") or {}).get("merchantName")
        merchants = [m.get("name") for m in hit.get("merchants") or [] if m.get("name")]
        image = hit.get("image") or ""
        offers.append(
            Offer(
                store=source,
                title=title,
                url=path or base_url,
                price=price,
                store_sku=str(hit.get("objectId") or hit.get("sourceId") or path),
                available=available,
                image_url=image or None,
                seller=seller,
                condition=_condition_from(title, hit.get("condition")),
                extra={
                    "aggregator": source,
                    "merchant_count": hit.get("storeCount"),
                    "merchants": merchants[:8],
                    "category": hit.get("categoryName"),
                    "lowering_percentage": hit.get("loweringPercentage"),
                    "competitiveness": hit.get("competitivenessIndex"),
                },
            )
        )
        if len(offers) >= limit:
            break
    return offers


def _condition_from(title: str, declared: str | None = None) -> str:
    # A plataforma Mosaico envia a condição no próprio payload; ela vale mais
    # que o título (muitos anúncios usados não escrevem "usado" no nome).
    declared_low = (declared or "").strip().lower()
    mapping = {
        "new": "new",
        "novo": "new",
        "used": "used",
        "usado": "used",
        "refurbished": "refurbished",
        "recondicionado": "refurbished",
        "openbox": "openbox",
        "open box": "openbox",
        "vitrine": "openbox",
    }
    if declared_low in mapping:
        return mapping[declared_low]
    low = (title or "").lower()
    if "usado" in low or "seminovo" in low:
        return "used"
    if "recondicionado" in low or "refurbished" in low:
        return "refurbished"
    if "vitrine" in low or "mostruario" in low or "open box" in low:
        return "openbox"
    if "novo" in low or "lacrado" in low:
        return "new"
    return "unknown"


class BuscapeAdapter(StoreAdapter):
    name = "buscape"
    label = "Buscapé"
    aggregator = True

    def search(self, query: str, limit: int = 30, **kwargs) -> list[Offer]:
        url = f"https://www.buscape.com.br/search?q={quote(query)}"
        response = self.get(url)
        return offers_from_mosaico_html(
            response.text, source=self.name, base_url="https://www.buscape.com.br", limit=limit
        )


class ZoomAdapter(StoreAdapter):
    name = "zoom"
    label = "Zoom"
    aggregator = True

    def search(self, query: str, limit: int = 30, **kwargs) -> list[Offer]:
        url = f"https://www.zoom.com.br/search?q={quote(query)}"
        response = self.get(url)
        return offers_from_mosaico_html(
            response.text, source=self.name, base_url="https://www.zoom.com.br", limit=limit
        )
