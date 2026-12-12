# -*- coding: utf-8 -*-
"""Busca unificada ao vivo (sem gravar no banco), para conferência manual."""
from __future__ import annotations

import time

from .collectors import StoreAdapter, get_adapters
from .display import store_label


def search_all(
    query: str,
    *,
    adapters: list[StoreAdapter] | None = None,
    limit: int = 10,
    stores: list[str] | None = None,
) -> list[dict]:
    adapters = adapters if adapters is not None else get_adapters(only=stores)
    results: list[dict] = []
    for adapter in adapters:
        started = time.monotonic()
        try:
            offers = adapter.search(query, limit=limit)
        except Exception as exc:  # noqa: BLE001
            results.append(
                {
                    "store": adapter.name,
                    "store_label": adapter.label,
                    "error": f"{type(exc).__name__}: {exc}",
                    "seconds": round(time.monotonic() - started, 1),
                }
            )
            continue
        for offer in offers:
            results.append(
                {
                    "store": adapter.name,
                    "store_label": store_label(adapter.name),
                    "title": offer.title,
                    "price": float(offer.price),
                    "url": offer.url,
                    "seller": offer.seller,
                    "condition": offer.condition,
                    "image_url": offer.image_url,
                    "available": offer.available,
                    "seconds": round(time.monotonic() - started, 1),
                    "error": "",
                }
            )
    results.sort(key=lambda row: (row.get("error") != "", row.get("price") or 0))
    return results
