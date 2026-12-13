# -*- coding: utf-8 -*-
"""Orquestração: busca → matching → snapshot → investigação → alerta."""
from __future__ import annotations

import time
import traceback
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Callable

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .alerts import detect_rules, dispatch_pending, save_alert
from .collectors import Offer, StoreAdapter, get_adapters
from .config import Settings, settings as default_settings
from .coupons import best_coupon
from .db import SessionLocal, get_setting, init_db, save_setting
from .display import store_label
from .investigation import fetch_page_text, investigate
from .market import historical_low, market_stats
from .matching import detect_condition, match_offer
from .models import (
    Investigation,
    Listing,
    PriceSnapshot,
    Product,
    StoreError,
    WatchItem,
    utcnow,
)
from .pricing import compute_total, estimate_import_tax, parse_brl

ProgressFn = Callable[[str], None]


@dataclass
class CollectionReport:
    items: int = 0
    offers_seen: int = 0
    offers_matched: int = 0
    snapshots: int = 0
    alerts_created: int = 0
    alerts_sent: int = 0
    alerts_blocked: int = 0
    deep_checks: int = 0
    discovered: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    started_at: str = ""
    finished_at: str = ""
    duration_seconds: float = 0.0

    def as_dict(self) -> dict:
        return {
            "items": self.items,
            "offers_seen": self.offers_seen,
            "offers_matched": self.offers_matched,
            "snapshots": self.snapshots,
            "alerts_created": self.alerts_created,
            "alerts_sent": self.alerts_sent,
            "alerts_blocked": self.alerts_blocked,
            "deep_checks": self.deep_checks,
            "discovered": self.discovered[:20],
            "errors": self.errors[:50],
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "duration_seconds": round(self.duration_seconds, 1),
        }

    def summary(self) -> str:
        base = (
            f"{self.items} produto(s), {self.offers_seen} ofertas vistas, "
            f"{self.offers_matched} compatíveis, {self.snapshots} snapshots, "
            f"{self.alerts_created} alerta(s) criado(s), {self.alerts_sent} enviado(s), "
            f"{self.alerts_blocked} bloqueado(s), {len(self.errors)} erro(s)"
        )
        if self.discovered:
            base += f", {len(self.discovered)} modelo(s) novo(s): {', '.join(self.discovered)}"
        return base


def collect(
    *,
    limit: int | None = None,
    category: str | None = None,
    query: str | None = None,
    stores: list[str] | None = None,
    deep_check: bool | None = None,
    send: bool = True,
    progress: ProgressFn | None = None,
    settings: Settings | None = None,
    adapters: list[StoreAdapter] | None = None,
    session: Session | None = None,
) -> CollectionReport:
    cfg = settings or default_settings
    init_db()
    started = time.monotonic()
    report = CollectionReport(started_at=utcnow().isoformat(timespec="seconds"))
    adapters = adapters if adapters is not None else get_adapters(only=stores)
    if not adapters:
        report.errors.append("nenhum coletor ativo (verifique tokens/configuração)")
        return report

    own_session = session is None
    session = session or SessionLocal()
    try:
        watch_items = _select_watch_items(session, limit=limit, category=category, query=query)
        if not watch_items:
            report.errors.append(
                "watchlist vazia — rode 'revenda discover' ou 'revenda add --query ...'"
            )
            return report

        deep_budget = cfg.max_deep_check_per_run if (deep_check if deep_check is not None else cfg.deep_check) else 0
        for index, watch in enumerate(watch_items, start=1):
            product = session.get(Product, watch.product_id)
            if product is None:
                continue
            label = f"[{index}/{len(watch_items)}] {product.name}"
            if progress:
                progress(label)
            try:
                item_report = _collect_item(
                    session,
                    product=product,
                    watch=watch,
                    adapters=adapters,
                    cfg=cfg,
                    deep_budget=deep_budget,
                    progress=progress,
                )
                report.items += 1
                report.offers_seen += item_report["offers_seen"]
                report.offers_matched += item_report["offers_matched"]
                report.snapshots += item_report["snapshots"]
                report.alerts_created += item_report["alerts_created"]
                report.alerts_blocked += item_report["alerts_blocked"]
                report.deep_checks += item_report["deep_checks"]
                deep_budget -= item_report["deep_checks"]
                report.errors.extend(item_report["errors"])
            except Exception as exc:  # noqa: BLE001 — um produto não derruba a coleta
                session.rollback()
                message = f"{product.name}: {type(exc).__name__}: {exc}"
                report.errors.append(message)
                if progress:
                    progress(f"  erro: {message}")
                _record_store_error(session, "collection", watch.query, message)
                session.commit()
        if send:
            # Descoberta de modelos fora do catálogo: roda no máximo a cada
            # `discovery_interval_minutes`, adicionando poucos produtos por vez.
            try:
                from .discovery import discover_new_products, discovery_due

                if discovery_due(session, cfg):
                    discovery = discover_new_products(session, settings=cfg)
                    report.discovered.extend(discovery.added)
                    report.errors.extend(
                        f"descoberta — {error}" for error in discovery.errors[:3]
                    )
                    save_setting(
                        session,
                        "last_discovery_at",
                        utcnow().isoformat(timespec="seconds"),
                    )
                    session.commit()
            except Exception as exc:  # noqa: BLE001 — descoberta não derruba a coleta
                session.rollback()
                report.errors.append(f"descoberta: {type(exc).__name__}: {exc}")
                session.commit()

            dispatch = dispatch_pending(session)
            report.alerts_sent += dispatch.get("sent", 0)
            if dispatch.get("reason"):
                report.errors.append(f"Telegram: {dispatch['reason']}")
            session.commit()

            # Sem alerta real, manda um resumo da rodada (o usuário pediu para
            # saber também quando nada foi encontrado).
            if report.alerts_sent == 0:
                _send_status(session, report, cfg)
    finally:
        if own_session:
            session.close()

    report.finished_at = utcnow().isoformat(timespec="seconds")
    report.duration_seconds = time.monotonic() - started
    return report


def _send_status(session: Session, report: CollectionReport, cfg: Settings) -> None:
    from .telegram import TelegramClient, format_status_message

    client = TelegramClient()
    if not client.token:
        return
    if not client.chat_id:
        client.chat_id = get_setting(session, "telegram_chat_id", "")
    if not client.chat_id:
        return
    message = format_status_message(
        items=report.items,
        offers_seen=report.offers_seen,
        new_offers=report.snapshots,
        alerts_sent=report.alerts_sent,
        alerts_blocked=report.alerts_blocked,
        discovered=report.discovered,
        errors=[
            error
            for error in report.errors
            if not error.startswith("Telegram")
            # Captcha do AliExpress é esperado e não muda a rodada.
            and "StoreBlocked" not in error
            and "bloqueio anti-bot" not in error
        ],
    )
    ok, error = client.send_message(message, chat_id=client.chat_id)
    if not ok:
        report.errors.append(f"Telegram (status): {error}")


def _select_watch_items(
    session: Session,
    *,
    limit: int | None,
    category: str | None,
    query: str | None,
) -> list[WatchItem]:
    stmt = (
        select(WatchItem)
        .join(Product, Product.id == WatchItem.product_id)
        .where(WatchItem.is_active.is_(True), Product.is_active.is_(True))
        .order_by(WatchItem.last_collected_at.is_(None).desc(), WatchItem.last_collected_at, WatchItem.id)
    )
    if category:
        stmt = stmt.where(Product.category == category)
    if query:
        like = f"%{query.strip()}%"
        stmt = stmt.where(WatchItem.query.ilike(like))
    if limit:
        stmt = stmt.limit(limit)
    return list(session.scalars(stmt).all())


def _collect_item(
    session: Session,
    *,
    product: Product,
    watch: WatchItem,
    adapters: list[StoreAdapter],
    cfg: Settings,
    deep_budget: int,
    progress: ProgressFn | None,
) -> dict:
    counts = {
        "offers_seen": 0,
        "offers_matched": 0,
        "snapshots": 0,
        "alerts_created": 0,
        "alerts_blocked": 0,
        "deep_checks": 0,
        "errors": [],
    }
    candidates: list[tuple[Offer, Listing, PriceSnapshot]] = []

    for adapter in adapters:
        try:
            offers = adapter.search(watch.query, limit=30)
        except Exception as exc:  # noqa: BLE001
            message = f"{store_label(adapter.name)}: {type(exc).__name__}: {exc}"
            counts["errors"].append(f"{product.name} — {message}")
            _record_store_error(session, adapter.name, watch.query, message)
            session.commit()
            continue
        count = 0
        for offer in offers:
            count += 1
            result = match_offer(product, offer)
            if not result.accepted:
                continue
            listing = _upsert_listing(session, product, offer)
            snapshot = _record_snapshot(session, product, listing, offer)
            if snapshot is None:
                continue
            counts["offers_matched"] += 1
            counts["snapshots"] += 1
            if offer.available:
                candidates.append((offer, listing, snapshot))
        counts["offers_seen"] += count
        session.commit()
        if progress and count:
            progress(f"  {adapter.label}: {count} anúncio(s)")
        if cfg.request_delay:
            time.sleep(cfg.request_delay)

    watch.last_collected_at = utcnow()
    session.commit()

    if not candidates:
        return counts

    # O alerta é sempre do melhor anúncio NOVO. Um usado mais barato não pode
    # esconder a oferta nova (e não é comparável ao preço de produto novo).
    new_candidates = [
        row for row in candidates if (row[1].condition or "new") == "new"
    ]
    stats = market_stats(
        session,
        product.id,
        condition="new",
        window_days=cfg.market_window_days,
    )
    best = min(new_candidates, key=lambda row: float(row[2].total or 0)) if new_candidates else None
    best_snapshot_id = best[2].id if best else None
    hist = historical_low(
        session,
        product.id,
        condition="new",
        before_snapshot_id=best_snapshot_id,
        window_days=cfg.history_window_days,
    )

    # Investiga todas as ofertas (sem deep check) para o dashboard mostrar
    # risco/veredito em cada anúncio, não só no vencedor.
    for _offer, listing, snapshot in candidates:
        result = investigate(
            product=product,
            listing=listing,
            snapshot=snapshot,
            stats=stats,
            historical=hist,
            page_text=None,
            deep_checked=False,
        )
        _save_investigation(session, snapshot.id, result)

    if best is None:
        session.commit()
        return counts

    _offer, best_listing, best_snapshot = best
    page_text = None
    deep_checked = False
    if (
        deep_budget > 0
        and stats.median
        and float(best_snapshot.total) < float(stats.median) * 0.93
    ):
        page_text = fetch_page_text(best_listing.url)
        deep_checked = page_text is not None
        counts["deep_checks"] = 1 if deep_checked else 0

    investigation = investigate(
        product=product,
        listing=best_listing,
        snapshot=best_snapshot,
        stats=stats,
        historical=hist,
        page_text=page_text,
        deep_checked=deep_checked,
    )
    _save_investigation(session, best_snapshot.id, investigation)

    decisions = detect_rules(product, best_snapshot, stats, hist, settings=cfg)
    if decisions:
        decision = decisions[0]
        alert = save_alert(
            session,
            product=product,
            listing=best_listing,
            snapshot=best_snapshot,
            stats=stats,
            decision=decision,
            investigation=investigation,
            settings=cfg,
        )
        if alert:
            counts["alerts_created"] += 1
            if alert.status == "blocked":
                counts["alerts_blocked"] += 1
    session.commit()
    return counts


VALID_CONDITIONS = {"new", "used", "refurbished", "openbox"}
# Lojas de vitrine própria (e o AliExpress, cujo catálogo de busca é de
# produtos novos) podem assumir "novo" quando nem a loja nem o título dizem
# nada. Agregadores (Buscapé/Zoom) não: anúncio sem condição declarada fica
# "unknown" e não entra no mercado de novos.
NEW_BY_DEFAULT_STORES = {"kabum", "carrefour", "aliexpress", "mercadolivre"}


def resolve_condition(offer: Offer) -> str:
    """Condição efetiva do anúncio, sem transformar usado em novo."""
    declared = (offer.condition or "").strip().lower()
    if declared in VALID_CONDITIONS:
        return declared
    detected = detect_condition(offer.title, offer.extra.get("description") if offer.extra else None)
    if detected in VALID_CONDITIONS:
        return detected
    if offer.store in NEW_BY_DEFAULT_STORES:
        return "new"
    return "unknown"


def _upsert_listing(session: Session, product: Product, offer: Offer) -> Listing:
    listing = session.scalars(
        select(Listing).where(
            Listing.store == offer.store,
            Listing.store_sku == offer.store_sku,
        )
    ).first()
    condition = resolve_condition(offer)
    if listing is None:
        listing = Listing(
            product_id=product.id,
            store=offer.store,
            store_sku=offer.store_sku,
            title=offer.title,
            url=offer.url,
            image_url=offer.image_url,
            seller=offer.seller,
            condition=condition,
            available=offer.available,
            extra=offer.extra,
            first_seen_at=utcnow(),
            last_seen_at=utcnow(),
        )
        session.add(listing)
        session.flush()
    else:
        listing.product_id = product.id
        listing.title = offer.title
        listing.url = offer.url
        listing.image_url = offer.image_url
        listing.seller = offer.seller
        listing.condition = condition
        listing.available = offer.available
        listing.extra = offer.extra
        listing.last_seen_at = utcnow()
        session.flush()
    return listing


def _record_snapshot(
    session: Session,
    product: Product,
    listing: Listing,
    offer: Offer,
    *,
    min_interval_hours: int = 8,
) -> PriceSnapshot | None:
    coupon, coupon_discount = best_coupon(session, offer.store, float(offer.price))
    tax, _detail = estimate_import_tax(offer.price, offer.store)
    total = compute_total(
        offer.price,
        coupon_discount=coupon_discount,
        shipping=offer.shipping,
        tax=tax,
    )
    last = session.scalars(
        select(PriceSnapshot)
        .where(PriceSnapshot.listing_id == listing.id)
        .order_by(PriceSnapshot.captured_at.desc())
        .limit(1)
    ).first()
    if last is not None:
        same = (
            abs(float(last.total) - float(total)) < 0.01
            and bool(last.available) == bool(offer.available)
        )
        recent = last.captured_at >= utcnow() - timedelta(hours=min_interval_hours)
        if same and recent:
            return None
    snapshot = PriceSnapshot(
        listing_id=listing.id,
        product_id=product.id,
        price=offer.price,
        list_price=offer.list_price,
        coupon_code=coupon.code if coupon else offer.coupon_code,
        coupon_discount=coupon_discount,
        shipping=offer.shipping,
        tax=tax,
        total=total,
        available=offer.available,
        captured_at=utcnow(),
    )
    session.add(snapshot)
    session.flush()
    return snapshot


def _save_investigation(session: Session, snapshot_id: int, result) -> None:
    existing = session.scalars(
        select(Investigation).where(Investigation.snapshot_id == snapshot_id)
    ).first()
    payload = result.as_dict()
    if existing:
        existing.risk_score = result.score
        existing.verdict = result.verdict
        existing.headline = result.headline
        existing.reasons = result.reasons
        existing.signals = payload["signals"]
        existing.deep_checked = result.deep_checked
    else:
        session.add(
            Investigation(
                snapshot_id=snapshot_id,
                risk_score=result.score,
                verdict=result.verdict,
                headline=result.headline,
                reasons=result.reasons,
                signals=payload["signals"],
                deep_checked=result.deep_checked,
            )
        )
    session.flush()


def _record_store_error(session: Session, store: str, query: str, error: str) -> None:
    session.add(StoreError(store=store, query=query, error=error[:2000]))
    session.flush()


def latest_offers(session: Session, *, limit: int = 50) -> list[dict]:
    """Último snapshot de cada anúncio, com produto/investigação."""
    # Rankeia por anúncio para não perder listings antigos quando há muitos
    # snapshots (o dashboard precisa do último preço de cada anúncio).
    ranked = (
        select(
            PriceSnapshot.id.label("snapshot_id"),
            func.row_number()
            .over(
                partition_by=PriceSnapshot.listing_id,
                order_by=PriceSnapshot.captured_at.desc(),
            )
            .label("position"),
        )
        .subquery()
    )
    rows = session.execute(
        select(PriceSnapshot, Listing, Product)
        .join(ranked, ranked.c.snapshot_id == PriceSnapshot.id)
        .join(Listing, Listing.id == PriceSnapshot.listing_id)
        .join(Product, Product.id == PriceSnapshot.product_id)
        .where(ranked.c.position == 1)
        .order_by(PriceSnapshot.captured_at.desc())
        .limit(limit)
    ).all()
    output = []
    for snapshot, listing, product in rows:
        investigation = session.scalars(
            select(Investigation).where(Investigation.snapshot_id == snapshot.id)
        ).first()
        output.append(
            {
                "snapshot_id": snapshot.id,
                "product": product.name,
                "product_id": product.id,
                "category": product.category,
                "store": listing.store,
                "seller": listing.seller,
                "condition": listing.condition,
                "title": listing.title,
                "url": listing.url,
                "image_url": listing.image_url,
                "price": float(snapshot.price),
                "total": float(snapshot.total),
                "list_price": float(snapshot.list_price) if snapshot.list_price else None,
                "shipping": float(snapshot.shipping) if snapshot.shipping is not None else None,
                "tax": float(snapshot.tax or 0),
                "coupon_discount": float(snapshot.coupon_discount or 0),
                "captured_at": snapshot.captured_at.isoformat(timespec="minutes"),
                "risk_score": investigation.risk_score if investigation else None,
                "verdict": investigation.verdict if investigation else None,
                "headline": investigation.headline if investigation else None,
            }
        )
    return output
