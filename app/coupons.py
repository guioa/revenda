# -*- coding: utf-8 -*-
"""Cupons: cadastro, validade e melhor desconto aplicável."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Coupon, utcnow


def add_coupon(
    session: Session,
    store: str,
    code: str,
    *,
    kind: str = "percent",
    value: float = 0,
    min_purchase: float = 0,
    valid_until: datetime | None = None,
) -> Coupon:
    coupon = Coupon(
        store=store.strip().lower(),
        code=code.strip(),
        kind=kind,
        value=value,
        min_purchase=min_purchase,
        valid_until=valid_until,
    )
    session.add(coupon)
    session.flush()
    return coupon


def active_coupons(session: Session, store: str, price: float) -> list[Coupon]:
    now = utcnow()
    rows = session.scalars(
        select(Coupon).where(
            Coupon.store == store.strip().lower(),
            Coupon.is_active.is_(True),
        )
    ).all()
    result = []
    for coupon in rows:
        if coupon.valid_until and coupon.valid_until < now:
            continue
        if float(coupon.min_purchase or 0) > float(price or 0):
            continue
        result.append(coupon)
    return result


def best_coupon(session: Session, store: str, price: float) -> tuple[Coupon | None, float]:
    """Retorna (cupom, desconto em reais) do melhor cupom aplicável."""
    best = None
    best_discount = 0.0
    for coupon in active_coupons(session, store, price):
        if coupon.kind == "percent":
            discount = float(price) * float(coupon.value) / 100.0
        elif coupon.kind == "fixed":
            discount = float(coupon.value)
        elif coupon.kind == "free_shipping":
            discount = 0.0
        else:
            discount = 0.0
        discount = min(discount, float(price))
        if discount > best_discount:
            best, best_discount = coupon, discount
    return best, round(best_discount, 2)
