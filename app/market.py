# -*- coding: utf-8 -*-
"""Estatísticas de mercado por produto (mediana, piso, mínimo histórico).

Deduplica ofertas de agregadores: Buscapé e Zoom podem mostrar o mesmo
vendedor/preço; contamos uma vez por (vendedor, total).
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .collectors.base import clean_text
from .models import Listing, PriceSnapshot, utcnow


@dataclass
class MarketSample:
    store: str
    seller: str | None
    title: str
    total: float
    url: str
    condition: str
    captured_at: str


@dataclass
class MarketStats:
    product_id: int
    median: float | None = None
    minimum: float | None = None
    maximum: float | None = None
    p25: float | None = None
    count: int = 0
    stores: int = 0
    samples: list[MarketSample] = field(default_factory=list)
    window_days: int = 30

    @property
    def has_market(self) -> bool:
        """Mínimo padrão (3 ofertas / 2 vendedores).

        As regras de alerta usam os limites configuráveis de ``Settings``
        (``REVENDA_MIN_OFFERS`` / ``REVENDA_MIN_STORES``); esta propriedade é
        só uma conveniência para diagnóstico e telas.
        """
        return self.count >= 3 and self.stores >= 2 and self.median is not None

    def as_dict(self) -> dict:
        return {
            "median": self.median,
            "minimum": self.minimum,
            "maximum": self.maximum,
            "p25": self.p25,
            "count": self.count,
            "stores": self.stores,
        }


def market_stats(
    session: Session,
    product_id: int,
    *,
    condition: str = "new",
    window_days: int = 30,
    exclude_snapshot_id: int | None = None,
) -> MarketStats:
    cutoff = utcnow() - timedelta(days=window_days)
    rows = session.execute(
        select(PriceSnapshot, Listing)
        .join(Listing, Listing.id == PriceSnapshot.listing_id)
        .where(
            PriceSnapshot.product_id == product_id,
            PriceSnapshot.captured_at >= cutoff,
            PriceSnapshot.total.is_not(None),
        )
        .order_by(PriceSnapshot.captured_at.desc())
    ).all()

    excluded_listing_id = None
    if exclude_snapshot_id:
        excluded_listing_id = session.scalar(
            select(PriceSnapshot.listing_id).where(PriceSnapshot.id == exclude_snapshot_id)
        )

    # Primeiro escolhe o snapshot mais recente de cada anúncio. A
    # disponibilidade só é checada depois: se o último preço ficou indisponível,
    # não podemos cair para um preço antigo do mesmo anúncio.
    latest_by_listing: dict[int, tuple[PriceSnapshot, Listing]] = {}
    for snapshot, listing in rows:
        if excluded_listing_id and listing.id == excluded_listing_id:
            continue
        if (listing.condition or "unknown") != condition:
            continue
        latest_by_listing.setdefault(listing.id, (snapshot, listing))

    deduped: dict[tuple[str, float], tuple[PriceSnapshot, Listing]] = {}
    for snapshot, listing in latest_by_listing.values():
        if not snapshot.available or not listing.available:
            continue
        effective = clean_text(listing.seller or "") or listing.store
        key = (effective.lower(), round(float(snapshot.total), 2))
        deduped.setdefault(key, (snapshot, listing))

    values = sorted(float(snapshot.total) for snapshot, _ in deduped.values() if snapshot.total is not None)
    if not values:
        return MarketStats(product_id=product_id, window_days=window_days)

    effective_stores = {
        clean_text(listing.seller or "") or listing.store for _, listing in deduped.values()
    }
    samples = [
        MarketSample(
            store=listing.store,
            seller=listing.seller,
            title=listing.title,
            total=float(snapshot.total),
            url=listing.url,
            condition=listing.condition or "unknown",
            captured_at=snapshot.captured_at.isoformat(timespec="minutes"),
        )
        for snapshot, listing in sorted(
            deduped.values(), key=lambda row: float(row[0].total)
        )[:12]
    ]
    p25 = None
    if len(values) >= 4:
        p25 = statistics.quantiles(values, n=4)[0]
    return MarketStats(
        product_id=product_id,
        median=float(statistics.median(values)),
        minimum=min(values),
        maximum=max(values),
        p25=p25,
        count=len(values),
        stores=len(effective_stores),
        samples=samples,
        window_days=window_days,
    )


def best_new_snapshot(
    session: Session,
    product_id: int,
    *,
    window_days: int = 30,
) -> tuple[PriceSnapshot, Listing] | None:
    """Melhor (menor total) anúncio NOVO mais recente de cada listing."""
    cutoff = utcnow() - timedelta(days=window_days)
    rows = session.execute(
        select(PriceSnapshot, Listing)
        .join(Listing, Listing.id == PriceSnapshot.listing_id)
        .where(
            PriceSnapshot.product_id == product_id,
            PriceSnapshot.captured_at >= cutoff,
            PriceSnapshot.total.is_not(None),
            Listing.condition == "new",
        )
        .order_by(PriceSnapshot.captured_at.desc())
    ).all()
    latest: dict[int, tuple[PriceSnapshot, Listing]] = {}
    for snapshot, listing in rows:
        latest.setdefault(listing.id, (snapshot, listing))
    # Só vale o snapshot mais recente: se ele está esgotado, o anúncio não
    # volta a ser "disponível" por causa de um preço antigo.
    latest = {
        listing_id: row
        for listing_id, row in latest.items()
        if row[0].available and row[1].available
    }
    if not latest:
        return None
    return min(latest.values(), key=lambda row: float(row[0].total))


@dataclass
class HistoricalLow:
    minimum: float | None
    count: int
    first_at: str | None
    span_hours: float


def historical_low(
    session: Session,
    product_id: int,
    *,
    condition: str = "new",
    before_snapshot_id: int | None = None,
    window_days: int = 90,
) -> HistoricalLow:
    cutoff = utcnow() - timedelta(days=window_days)
    query = (
        select(PriceSnapshot, Listing)
        .join(Listing, Listing.id == PriceSnapshot.listing_id)
        .where(
            PriceSnapshot.product_id == product_id,
            PriceSnapshot.captured_at >= cutoff,
            PriceSnapshot.available.is_(True),
            PriceSnapshot.total.is_not(None),
            Listing.condition == condition,
        )
        .order_by(PriceSnapshot.captured_at.asc())
    )
    if before_snapshot_id:
        query = query.where(PriceSnapshot.id < before_snapshot_id)
    rows = session.execute(query).all()
    if not rows:
        return HistoricalLow(None, 0, None, 0.0)
    values = [float(snapshot.total) for snapshot, _ in rows]
    first_at = rows[0][0].captured_at
    last_at = rows[-1][0].captured_at
    span = (last_at - first_at).total_seconds() / 3600
    return HistoricalLow(min(values), len(values), first_at.isoformat(timespec="minutes"), span)
