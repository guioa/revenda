# -*- coding: utf-8 -*-
"""Regras de alerta, cooldown e envio."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import Settings, settings as default_settings
from .display import condition_label, store_label, verdict_icon, verdict_label
from .market import HistoricalLow, MarketStats
from .models import Alert, Listing, PriceSnapshot, Product, utcnow
from .pricing import discount_pct, money
from .telegram import TelegramClient, format_alert_message, photo_caption


@dataclass
class AlertDecision:
    rule: str
    reference: float | None
    discount: float | None
    label: str


def detect_rules(
    product: Product,
    snapshot: PriceSnapshot,
    stats: MarketStats,
    historical: HistoricalLow | None = None,
    *,
    settings: Settings | None = None,
) -> list[AlertDecision]:
    cfg = settings or default_settings
    total = float(snapshot.total or 0)
    decisions: list[AlertDecision] = []

    has_market = (
        stats.median is not None
        and stats.count >= cfg.min_offers_for_market
        and stats.stores >= cfg.min_stores_for_market
    )
    if has_market:
        if total <= float(stats.median) * (1 - cfg.price_drop_threshold):
            pct = discount_pct(total, stats.median)
            decisions.append(
                AlertDecision(
                    rule="below_market",
                    reference=float(stats.median),
                    discount=pct,
                    label=f"abaixo da mediana do mercado ({pct * 100:.0f}%)",
                )
            )

    if (
        historical
        and historical.minimum
        and historical.count >= 5
        and historical.span_hours >= 24
        and total <= float(historical.minimum) * (1 - cfg.historical_drop_threshold)
    ):
        pct = discount_pct(total, historical.minimum)
        decisions.append(
            AlertDecision(
                rule="historical_low",
                reference=float(historical.minimum),
                discount=pct,
                label=f"novo mínimo histórico ({pct * 100:.0f}% abaixo)",
            )
        )

    if product.target_price is not None and total <= float(product.target_price):
        pct = discount_pct(total, float(product.target_price))
        decisions.append(
            AlertDecision(
                rule="target_price",
                reference=float(product.target_price),
                discount=pct,
                label=f"atingiu o preço-alvo ({money(product.target_price)})",
            )
        )

    decisions.sort(key=lambda d: d.discount or 0, reverse=True)
    return decisions


def save_alert(
    session: Session,
    *,
    product: Product,
    listing: Listing,
    snapshot: PriceSnapshot,
    stats: MarketStats,
    decision: AlertDecision,
    investigation,
    settings: Settings | None = None,
) -> Alert | None:
    cfg = settings or default_settings

    # Última barreira: alerta é sempre de produto novo e disponível. Usado,
    # recondicionado, open box ou anúncio esgotado nunca vira alerta de oferta.
    if (listing.condition or "unknown") != "new":
        return None
    if not snapshot.available or not listing.available:
        return None

    cooldown_start = utcnow() - timedelta(hours=cfg.alert_cooldown_hours)

    message = format_alert_message(
        product=product,
        listing=listing,
        snapshot=snapshot,
        stats=stats,
        decision=decision,
        investigation=investigation,
    )
    status = "blocked" if investigation.verdict == "avoid" else "pending"

    recent = session.scalars(
        select(Alert).where(
            Alert.product_id == product.id,
            Alert.rule == decision.rule,
            Alert.created_at >= cooldown_start,
            # Um alerta bloqueado (suspeita) não pode silenciar uma oferta
            # legítima do mesmo produto nas próximas horas.
            Alert.status != "blocked",
        )
    ).first()
    if recent:
        return None
    already = session.scalars(
        select(Alert).where(
            Alert.snapshot_id == snapshot.id,
            Alert.rule == decision.rule,
        )
    ).first()
    if already:
        # Suspeita repetida não pode duplicar linhas a cada `check-alerts`.
        if status == "blocked" or already.status != "blocked":
            return None
        # A mesma oferta antes bloqueada agora foi considerada legítima:
        # reaproveita a linha bloqueada em vez de criar outro alerta.
        already.status = "pending"
        already.message = message
        already.risk_score = investigation.score
        already.verdict = investigation.verdict
        already.title = (
            f"{verdict_icon(investigation.verdict)} {product.name} — "
            f"{store_label(listing.store)}"
        )
        already.error = None
        already.created_at = utcnow()
        session.flush()
        return already

    # Bloqueios também não devem duplicar: dois SKUs do mesmo produto com o
    # mesmo preço geram uma suspeita só, por 24h.
    if status == "blocked":
        recent_blocked = session.scalars(
            select(Alert).where(
                Alert.product_id == product.id,
                Alert.rule == decision.rule,
                Alert.status == "blocked",
                Alert.created_at >= utcnow() - timedelta(hours=24),
            )
        ).first()
        if recent_blocked:
            return None

    # O mesmo anúncio no mesmo preço não deve notificar de novo a cada coleta
    # após o cooldown. Só um preço menor reabre a oportunidade (72h).
    last_same = session.execute(
        select(Alert, PriceSnapshot)
        .join(PriceSnapshot, PriceSnapshot.id == Alert.snapshot_id)
        .where(
            Alert.product_id == product.id,
            Alert.rule == decision.rule,
            Alert.status.in_(("pending", "sent")),
            PriceSnapshot.listing_id == listing.id,
            Alert.created_at >= utcnow() - timedelta(hours=72),
        )
        .order_by(Alert.created_at.desc())
        .limit(1)
    ).first()
    if last_same and float(snapshot.total or 0) >= float(last_same[1].total or 0):
        return None

    alert = Alert(
        product_id=product.id,
        snapshot_id=snapshot.id,
        rule=decision.rule,
        title=f"{verdict_icon(investigation.verdict)} {product.name} — {store_label(listing.store)}",
        message=message,
        risk_score=investigation.score,
        verdict=investigation.verdict,
        status=status,
    )
    session.add(alert)
    session.flush()
    return alert


def dispatch_pending(
    session: Session,
    *,
    client: TelegramClient | None = None,
    limit: int = 20,
) -> dict:
    """Envia alertas pendentes. Retorna contadores."""
    telegram = client or TelegramClient()
    if not telegram.token:
        return {"sent": 0, "failed": 0, "skipped": 0, "reason": "token do Telegram ausente"}
    if not telegram.chat_id:
        from .db import get_setting

        telegram.chat_id = get_setting(session, "telegram_chat_id", "")
    if not telegram.chat_id:
        return {
            "sent": 0,
            "failed": 0,
            "skipped": 0,
            "reason": "chat_id ausente: envie /start para o bot e rode telegram-discover --save",
        }

    alerts = session.scalars(
        select(Alert).where(Alert.status == "pending").order_by(Alert.created_at).limit(limit)
    ).all()
    sent = failed = skipped = 0
    now = utcnow()
    for alert in alerts:
        # Um alerta antigo pode estar desatualizado: revalida anúncio, preço e
        # disponibilidade antes de enviar. Evita mandar oferta esgotada/usada
        # que ficou pendente por horas (ou dias) até o chat_id existir.
        snapshot = (
            session.get(PriceSnapshot, alert.snapshot_id) if alert.snapshot_id else None
        )
        listing = session.get(Listing, snapshot.listing_id) if snapshot else None
        if alert.created_at < now - timedelta(hours=48):
            alert.status = "failed"
            alert.error = "alerta expirado (mais de 48h sem envio)"
            skipped += 1
            continue
        if (
            snapshot is None
            or listing is None
            or not snapshot.available
            or not listing.available
            or (listing.condition or "unknown") != "new"
        ):
            alert.status = "failed"
            alert.error = "oferta indisponível ou não é mais produto novo"
            skipped += 1
            continue
        # Foto do produto como legenda; se a imagem falhar ou a legenda não
        # couber, envia o alerta completo como texto (nunca perde a oferta).
        image = (listing.image_url or "").strip()
        ok = False
        error = ""
        if image.startswith(("http://", "https://")) and hasattr(telegram, "send_photo"):
            caption = photo_caption(alert.message)
            if caption:
                ok, error = telegram.send_photo(
                    image, caption, chat_id=telegram.chat_id
                )
        if not ok:
            ok, error = telegram.send_message(alert.message, chat_id=telegram.chat_id)
        if ok:
            alert.status = "sent"
            alert.sent_at = utcnow()
            alert.error = None
            sent += 1
        else:
            alert.status = "failed"
            alert.error = (error or "erro desconhecido")[:500]
            failed += 1
    session.flush()
    return {"sent": sent, "failed": failed, "skipped": skipped, "reason": ""}


def recheck_alerts(session: Session, *, settings: Settings | None = None) -> dict:
    """Reavalia o último snapshot de cada produto e cria alertas pendentes."""
    from .investigation import investigate
    from .market import best_new_snapshot, historical_low, market_stats

    cfg = settings or default_settings
    products = session.scalars(select(Product).where(Product.is_active.is_(True))).all()
    created = 0
    for product in products:
        row = best_new_snapshot(session, product.id, window_days=cfg.market_window_days)
        if not row:
            continue
        snapshot, listing = row
        if not snapshot.available or not listing.available:
            continue
        if (listing.condition or "unknown") != "new":
            continue
        stats = market_stats(
            session,
            product.id,
            condition=listing.condition or "new",
            window_days=cfg.market_window_days,
        )
        hist = historical_low(
            session,
            product.id,
            condition=listing.condition or "new",
            before_snapshot_id=snapshot.id,
            window_days=cfg.history_window_days,
        )
        decisions = detect_rules(product, snapshot, stats, hist, settings=cfg)
        if not decisions:
            continue
        result = investigate(
            product=product,
            listing=listing,
            snapshot=snapshot,
            stats=stats,
            historical=hist,
            page_text=None,
            deep_checked=False,
        )
        for decision in decisions:
            alert = save_alert(
                session,
                product=product,
                listing=listing,
                snapshot=snapshot,
                stats=stats,
                decision=decision,
                investigation=result,
                settings=cfg,
            )
            if alert:
                created += 1
                break
    session.flush()
    return {"created": created}
