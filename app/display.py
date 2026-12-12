# -*- coding: utf-8 -*-
"""Textos e rótulos usados na CLI, alertas e dashboard."""
from __future__ import annotations

from .pricing import money

STORE_LABELS = {
    "kabum": "KaBuM!",
    "carrefour": "Carrefour",
    "aliexpress": "AliExpress",
    "buscape": "Buscapé",
    "zoom": "Zoom",
    "mercadolivre": "Mercado Livre",
    "amazon": "Amazon",
    "magalu": "Magazine Luiza",
    "americanas": "Americanas",
    "fastshop": "Fast Shop",
}

CATEGORY_LABELS = {
    "iphone": "iPhone",
    "phone": "Celular",
    "smartwatch": "Relógio digital",
    "headphone": "Fone de ouvido",
    "other": "Outro",
}

CONDITION_LABELS = {
    "new": "Novo",
    "used": "Usado",
    "refurbished": "Recondicionado",
    "openbox": "Open box / vitrine",
    "unknown": "Não informado",
}

VERDICT_LABELS = {
    "legit": "Preço explicado",
    "attention": "Atenção",
    "avoid": "Suspeita",
    "unknown": "Não analisado",
}

VERDICT_ICONS = {
    "legit": "✅",
    "attention": "⚠️",
    "avoid": "🚩",
    "unknown": "❔",
}


def store_label(store: str | None) -> str:
    return STORE_LABELS.get((store or "").lower(), (store or "—").title())


def category_label(category: str | None) -> str:
    return CATEGORY_LABELS.get((category or "").lower(), (category or "—").title())


def condition_label(condition: str | None) -> str:
    return CONDITION_LABELS.get((condition or "unknown").lower(), condition or "—")


def verdict_label(verdict: str | None) -> str:
    return VERDICT_LABELS.get((verdict or "unknown").lower(), verdict or "—")


def verdict_icon(verdict: str | None) -> str:
    return VERDICT_ICONS.get((verdict or "unknown").lower(), "❔")


def short_title(title: str, limit: int = 90) -> str:
    title = " ".join((title or "").split())
    return title if len(title) <= limit else title[: limit - 1].rstrip() + "…"


def price_line(price, total=None) -> str:
    if total is not None and abs(float(total) - float(price or 0)) > 0.01:
        return f"{money(price)} (total {money(total)})"
    return money(price)
