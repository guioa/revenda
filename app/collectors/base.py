# -*- coding: utf-8 -*-
"""Estruturas comuns dos coletores de loja."""
from __future__ import annotations

import time
import unicodedata
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from decimal import Decimal

import httpx

from ..config import settings
from ..pricing import parse_brl, to_decimal


@dataclass
class Offer:
    store: str
    title: str
    url: str
    price: Decimal
    store_sku: str
    list_price: Decimal | None = None
    ean: str | None = None
    available: bool = True
    shipping: Decimal | None = None
    coupon_code: str | None = None
    image_url: str | None = None
    seller: str | None = None
    condition: str = "unknown"
    extra: dict = field(default_factory=dict)

    @property
    def price_float(self) -> float:
        return float(self.price or 0)

    def __post_init__(self) -> None:
        self.price = to_decimal(self.price) or Decimal("0")
        self.list_price = to_decimal(self.list_price)
        if self.shipping is not None:
            self.shipping = to_decimal(self.shipping)
        self.title = " ".join((self.title or "").split())
        self.store_sku = str(self.store_sku or self.url or self.title)[:160]


class StoreError(RuntimeError):
    pass


class StoreBlocked(StoreError):
    pass


class StoreAdapter(ABC):
    name: str = "base"
    label: str = "Loja"
    # Lojas que são agregadores: o preço é o menor entre vários vendedores.
    aggregator: bool = False

    def __init__(self, *, timeout: float | None = None, user_agent: str | None = None):
        self.timeout = timeout or settings.http_timeout
        self.user_agent = user_agent or settings.user_agent

    def headers(self) -> dict:
        return {
            "User-Agent": self.user_agent,
            "Accept-Language": "pt-BR,pt;q=0.9",
            "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
        }

    def client(self) -> httpx.Client:
        return httpx.Client(
            headers=self.headers(),
            follow_redirects=True,
            timeout=self.timeout,
        )

    def get(self, url: str, **kwargs) -> httpx.Response:
        last_error: Exception | None = None
        for attempt in range(2):
            try:
                with self.client() as client:
                    response = client.get(url, **kwargs)
                if response.status_code in {403, 429, 503}:
                    raise StoreBlocked(f"HTTP {response.status_code} em {url}")
                response.raise_for_status()
                return response
            except StoreBlocked:
                raise
            except Exception as exc:  # rede instável: tenta mais uma vez
                last_error = exc
                if attempt == 0:
                    time.sleep(1.2)
        raise StoreError(f"falha ao acessar {url}: {last_error}")

    @abstractmethod
    def search(self, query: str, limit: int = 30, **kwargs) -> list[Offer]:
        raise NotImplementedError


def clean_text(value: str | None) -> str:
    if not value:
        return ""
    return " ".join(
        unicodedata.normalize("NFKD", str(value))
        .encode("ascii", "ignore")
        .decode("ascii")
        .replace("\xa0", " ")
        .split()
    ).strip()


def price_from(value) -> Decimal | None:
    if value is None or value == "":
        return None
    return parse_brl(value)
