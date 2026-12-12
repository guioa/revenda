# -*- coding: utf-8 -*-
"""Registro de coletores."""
from __future__ import annotations

from .aliexpress import AliExpressAdapter
from .base import Offer, StoreAdapter, StoreBlocked, StoreError
from .buscape import BuscapeAdapter, ZoomAdapter
from .carrefour import CarrefourAdapter
from .kabum import KabumAdapter
from .mercadolivre import MercadoLivreAdapter

ALL_ADAPTERS = [
    KabumAdapter,
    CarrefourAdapter,
    AliExpressAdapter,
    BuscapeAdapter,
    ZoomAdapter,
    MercadoLivreAdapter,
]


def get_adapters(
    *, only: list[str] | None = None, include_ml: bool = True
) -> list[StoreAdapter]:
    adapters: list[StoreAdapter] = []
    for cls in ALL_ADAPTERS:
        adapter = cls()
        if cls is MercadoLivreAdapter:
            if not include_ml or not adapter.enabled:
                continue
        if only and adapter.name not in only:
            continue
        adapters.append(adapter)
    return adapters


__all__ = [
    "Offer",
    "StoreAdapter",
    "StoreError",
    "StoreBlocked",
    "get_adapters",
    "ALL_ADAPTERS",
]
