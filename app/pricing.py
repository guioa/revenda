# -*- coding: utf-8 -*-
"""Preço, frete, imposto e o "total real" usado nas comparações."""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from .config import Settings, settings as default_settings

TWO_PLACES = Decimal("0.01")
MONEY_RE = re.compile(r"R\$\s*([\d.]+(?:,\d{2})?)")
NUMBER_RE = re.compile(r"(\d{1,3}(?:\.\d{3})+(?:,\d{2})?|\d+(?:,\d{2})?|\d+\.\d{2})")

IMPORTED_STORES = {"aliexpress", "shopee", "amazon_us"}


def to_decimal(value) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return value
    if isinstance(value, (int, float)):
        try:
            return Decimal(str(value))
        except InvalidOperation:
            return None
    return parse_brl(value)


def parse_brl(value) -> Decimal | None:
    """Converte ``R$ 1.234,56``, ``3299`` ou ``3.299,00`` em Decimal.

    Evita capturar parcelas (ex.: "12x de R$ 299,00") quando a string tem
    apenas um preço à vista; se houver mais de um valor, usa o primeiro.
    """
    if value is None:
        return None
    if isinstance(value, (int, float, Decimal)):
        return to_decimal(value)
    text = str(value).replace("\xa0", " ").strip()
    if not text:
        return None
    text = re.sub(r"(?i)a partir de|por apenas|somente|de\s*:", " ", text).strip()

    match = MONEY_RE.search(text)
    if match:
        raw = match.group(1)
    else:
        match = NUMBER_RE.search(text)
        if not match:
            return None
        raw = match.group(1)

    raw = raw.strip()
    if "," in raw:
        raw = raw.replace(".", "").replace(",", ".")
    else:
        # 3.299 é milhar no padrão brasileiro; 3299.00 é decimal.
        if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", raw):
            raw = raw.replace(".", "")
    try:
        return Decimal(raw).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
    except InvalidOperation:
        return None


def money(value, *, prefix: str = "R$ ") -> str:
    dec = to_decimal(value)
    if dec is None:
        return "—"
    formatted = f"{dec:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{prefix}{formatted}"


def compute_total(
    price,
    *,
    coupon_discount=0,
    shipping=None,
    tax=0,
) -> Decimal:
    """Total = preço − cupom + frete + imposto.

    Frete desconhecido (None) não é somado nem vira 0; fica marcado à parte.
    """
    price_d = to_decimal(price) or Decimal("0")
    coupon_d = to_decimal(coupon_discount) or Decimal("0")
    shipping_d = to_decimal(shipping) or Decimal("0")
    tax_d = to_decimal(tax) or Decimal("0")
    total = max(Decimal("0"), price_d - coupon_d) + max(Decimal("0"), shipping_d) + max(
        Decimal("0"), tax_d
    )
    return total.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def estimate_import_tax(
    price,
    store: str,
    *,
    settings: Settings | None = None,
) -> tuple[Decimal, dict]:
    """Estimativa de imposto de importação para lojas internacionais.

    Retorna (imposto, detalhamento). Lojas nacionais: 0.
    """
    cfg = settings or default_settings
    price_d = to_decimal(price) or Decimal("0")
    if store.lower() not in IMPORTED_STORES:
        return Decimal("0.00"), {"applied": False, "reason": "loja nacional"}
    if config_disabled(cfg):
        return Decimal("0.00"), {"applied": False, "reason": "estimativa desativada"}
    base_rate = Decimal(str(cfg.import_tax_rate))
    icms_rate = Decimal(str(cfg.import_icms_rate))
    import_tax = (price_d * base_rate).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
    # ICMS entra por dentro: preço * icms / (1 - icms)
    icms = (price_d * icms_rate / (Decimal("1") - icms_rate)).quantize(
        TWO_PLACES, rounding=ROUND_HALF_UP
    )
    total = (import_tax + icms).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
    return total, {
        "applied": True,
        "import_rate": float(base_rate),
        "icms_rate": float(icms_rate),
        "import_tax": float(import_tax),
        "icms": float(icms),
    }


def config_disabled(cfg: Settings) -> bool:
    return cfg.import_tax_rate <= 0 and cfg.import_icms_rate <= 0


def discount_pct(price, reference) -> float | None:
    """Quanto ``price`` está abaixo de ``reference`` (0.15 = 15% abaixo)."""
    p = to_decimal(price)
    r = to_decimal(reference)
    if p is None or r is None or r <= 0:
        return None
    return float((r - p) / r)


def format_pct(value: float | None) -> str:
    if value is None:
        return "—"
    return f"{value * 100:+.1f}%".replace("+", "+") if value >= 0 else f"{value * 100:.1f}%"
