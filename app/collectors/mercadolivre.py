# -*- coding: utf-8 -*-
"""Coletor Mercado Livre via API oficial.

Precisa de ``REVENDA_ML_ACCESS_TOKEN``. Sem token o adaptador fica desativado.
"""
from __future__ import annotations

import httpx

from ..config import settings
from ..pricing import to_decimal
from .base import Offer, StoreAdapter, StoreError, price_from


class MercadoLivreAdapter(StoreAdapter):
    name = "mercadolivre"
    label = "Mercado Livre"

    def __init__(self, token: str | None = None, **kwargs):
        super().__init__(**kwargs)
        self.token = token or settings.ml_access_token

    @property
    def enabled(self) -> bool:
        return bool(self.token)

    def search(self, query: str, limit: int = 30, **kwargs) -> list[Offer]:
        if not self.token:
            raise StoreError("Mercado Livre: defina REVENDA_ML_ACCESS_TOKEN")
        url = "https://api.mercadolibre.com/sites/MLB/search"
        headers = {"Authorization": f"Bearer {self.token}"}
        with httpx.Client(headers=headers, timeout=self.timeout) as client:
            response = client.get(url, params={"q": query, "limit": min(limit, 50)})
        if response.status_code == 401:
            raise StoreError("Mercado Livre: token inválido/expirado")
        if response.status_code == 403:
            raise StoreError("Mercado Livre: acesso negado (verifique o app/token)")
        response.raise_for_status()
        data = response.json()
        offers: list[Offer] = []
        for item in data.get("results") or []:
            price = price_from(item.get("price"))
            if price is None or price <= 0:
                continue
            shipping = item.get("shipping") or {}
            free = bool(shipping.get("free_shipping"))
            seller = item.get("seller") or {}
            attributes = {a.get("id"): a.get("value_name") for a in item.get("attributes") or []}
            gtin = attributes.get("GTIN") or attributes.get("EAN") or attributes.get("UPC")
            condition_raw = (item.get("condition") or "").lower()
            condition = "new" if condition_raw == "new" else "used" if condition_raw == "used" else "unknown"
            offers.append(
                Offer(
                    store="mercadolivre",
                    title=item.get("title") or "",
                    url=item.get("permalink") or "",
                    price=price,
                    store_sku=str(item.get("id")),
                    list_price=price_from(item.get("original_price")),
                    ean=str(gtin) if gtin else None,
                    available=int(item.get("available_quantity") or 0) > 0,
                    shipping=to_decimal(0) if free else None,
                    image_url=item.get("thumbnail"),
                    seller=seller.get("nickname") or str(seller.get("id") or "") or None,
                    condition=condition,
                    extra={
                        "seller_id": seller.get("id"),
                        "sold_quantity": item.get("sold_quantity"),
                        "official_store_id": item.get("official_store_id"),
                        "free_shipping": free,
                    },
                )
            )
        return offers[:limit]
