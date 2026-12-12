# -*- coding: utf-8 -*-
"""Dashboard Streamlit do Revenda Radar."""
from __future__ import annotations

import html
import statistics
import sys
from collections import defaultdict
from datetime import timedelta
from pathlib import Path

import pandas as pd
import streamlit as st
from sqlalchemy import select

# Garante o pacote `app` mesmo quando o AppTest/Streamlit executa o arquivo
# a partir da pasta dashboard/ (sys.path[0] = dashboard).
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.alerts import dispatch_pending, recheck_alerts
from app.catalog import CATALOG, CATEGORIES, add_custom_product, set_target, sync_catalog
from app.collection import collect, latest_offers
from app.config import settings
from app.db import SessionLocal, get_setting, init_db, save_setting
from app.display import (
    category_label,
    condition_label,
    money,
    store_label,
    verdict_icon,
    verdict_label,
)
from app.models import Alert, Investigation, Listing, PriceSnapshot, Product, WatchItem, utcnow
from app.pricing import discount_pct
from app.telegram import TelegramClient, discover_chat_ids, mask_token

st.set_page_config(
    page_title="Revenda Radar",
    page_icon="📡",
    layout="wide",
    initial_sidebar_state="expanded",
)

CSS = """
<style>
  :root { --rose:#f43f5e; --cyan:#22d3ee; --ink:#0b1220; --panel:#131c2e; --line:#243149; }
  .stApp { background: radial-gradient(1200px 500px at 15% -10%, #1b2b4a 0%, #0b1220 55%); }
  .hero {
    padding: 22px 26px; border-radius: 20px; margin-bottom: 16px;
    background: linear-gradient(120deg, rgba(244,63,94,.22), rgba(34,211,238,.10));
    border: 1px solid rgba(244,63,94,.35);
  }
  .hero h1 { margin:0; font-size: 2.1rem; letter-spacing:-.03em; }
  .hero p { margin:6px 0 0; color:#9fb0c9; }
  .badge { display:inline-block; padding:2px 8px; border-radius:999px; font-size:.75rem; font-weight:600; margin-right:4px; }
  .b-legit { background:#064e3b; color:#6ee7b7; }
  .b-attention { background:#78350f; color:#fcd34d; }
  .b-avoid { background:#7f1d1d; color:#fca5a5; }
  .b-new { background:#0c4a6e; color:#7dd3fc; }
  .b-used { background:#422006; color:#fbbf24; }
  .deal {
    border:1px solid var(--line); border-radius:16px; padding:16px 18px; margin:10px 0;
    background: linear-gradient(180deg, rgba(19,28,46,.95), rgba(11,18,32,.95));
  }
  .deal h3 { margin:0 0 4px; font-size:1.05rem; }
  .deal .price { font-size:1.55rem; font-weight:800; color:#f8fafc; }
  .deal .meta { color:#9fb0c9; font-size:.88rem; margin:4px 0 8px; }
  .deal ul { margin:6px 0 8px 18px; color:#cbd5e1; font-size:.9rem; }
  .deal a { color:#22d3ee; font-weight:600; text-decoration:none; }
  div[data-testid="stMetric"] { background:rgba(19,28,46,.85); border:1px solid var(--line); padding:12px; border-radius:14px; }
  .stTabs [data-baseweb="tab-list"] { gap:8px; }
  .stTabs [data-baseweb="tab"] { background:rgba(19,28,46,.7); border-radius:999px; padding:6px 16px; }
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)


def _flash(message: str, kind: str = "success") -> None:
    st.session_state["flash"] = (kind, message)


def _show_flash() -> None:
    item = st.session_state.pop("flash", None)
    if not item:
        return
    kind, message = item
    if kind == "error":
        st.error(message)
    elif kind == "warning":
        st.warning(message)
    else:
        st.success(message)


def _ensure_data() -> None:
    init_db()
    with SessionLocal() as session:
        if not session.scalars(select(Product).limit(1)).first():
            sync_catalog(session)
            session.commit()


def _category_filter() -> str:
    options = ["Todos"] + [category_label(c) for c in CATEGORIES]
    choice = st.selectbox("Categoria", options, key="category_filter")
    return "" if choice == "Todos" else CATEGORIES[options.index(choice) - 1]


def _load_offers(limit: int = 250) -> list[dict]:
    with SessionLocal() as session:
        offers = latest_offers(session, limit=limit)
        # mediana por produto entre as ofertas mais recentes
        by_product: dict[int, list[float]] = defaultdict(list)
        for offer in offers:
            if (offer.get("condition") or "new") == "new":
                by_product[offer["product_id"]].append(offer["total"])
        medians = {
            product_id: statistics.median(values)
            for product_id, values in by_product.items()
            if values
        }
        for offer in offers:
            reference = medians.get(offer["product_id"])
            offer["market_median"] = reference
            offer["below_pct"] = discount_pct(offer["total"], reference) if reference else None
            offer["store_label"] = store_label(offer["store"])
            offer["condition_label"] = condition_label(offer["condition"])
            offer["verdict_label"] = verdict_label(offer["verdict"])
            offer["icon"] = verdict_icon(offer["verdict"])
    return offers


def _load_alerts(limit: int = 100) -> list[dict]:
    with SessionLocal() as session:
        rows = session.execute(
            select(Alert, PriceSnapshot, Listing, Product, Investigation)
            .join(PriceSnapshot, PriceSnapshot.id == Alert.snapshot_id)
            .join(Listing, Listing.id == PriceSnapshot.listing_id)
            .join(Product, Product.id == Alert.product_id)
            .outerjoin(Investigation, Investigation.snapshot_id == Alert.snapshot_id)
            .order_by(Alert.created_at.desc())
            .limit(limit)
        ).all()
        result = []
        for alert, snapshot, listing, product, investigation in rows:
            result.append(
                {
                    "id": alert.id,
                    "created_at": alert.created_at,
                    "status": alert.status,
                    "rule": alert.rule,
                    "title": alert.title,
                    "risk_score": alert.risk_score,
                    "verdict": alert.verdict,
                    "message": alert.message,
                    "error": alert.error,
                    "product": product.name,
                    "product_id": product.id,
                    "store": store_label(listing.store),
                    "seller": listing.seller,
                    "condition": condition_label(listing.condition),
                    "url": listing.url,
                    "image_url": listing.image_url,
                    "total": float(snapshot.total),
                    "price": float(snapshot.price),
                    "shipping": float(snapshot.shipping) if snapshot.shipping is not None else None,
                    "tax": float(snapshot.tax or 0),
                    "condition_raw": listing.condition,
                    "reasons": (investigation.reasons if investigation else []) or [],
                    "signals": (investigation.signals if investigation else []) or [],
                    "headline": investigation.headline if investigation else "Sem análise",
                }
            )
    return result


def _load_products() -> list[dict]:
    with SessionLocal() as session:
        products = session.scalars(
            select(Product).where(Product.is_active.is_(True)).order_by(Product.category, Product.name)
        ).all()
        result = []
        for product in products:
            watches = session.scalars(
                select(WatchItem).where(WatchItem.product_id == product.id)
            ).all()
            last = max((w.last_collected_at for w in watches if w.last_collected_at), default=None)
            result.append(
                {
                    "id": product.id,
                    "key": product.catalog_key or "custom",
                    "name": product.name,
                    "category": product.category,
                    "category_label": category_label(product.category),
                    "query": ", ".join(w.query for w in watches),
                    "target_price": float(product.target_price) if product.target_price else None,
                    "last_collected": last,
                    "watches": len(watches),
                }
            )
    return result


def _load_history(product_id: int, days: int = 60) -> pd.DataFrame:
    cutoff = utcnow() - timedelta(days=days)
    with SessionLocal() as session:
        rows = session.execute(
            select(PriceSnapshot, Listing)
            .join(Listing, Listing.id == PriceSnapshot.listing_id)
            .where(
                PriceSnapshot.product_id == product_id,
                PriceSnapshot.captured_at >= cutoff,
                PriceSnapshot.available.is_(True),
            )
            .order_by(PriceSnapshot.captured_at)
        ).all()
        data = [
            {
                "data": snapshot.captured_at,
                "total": float(snapshot.total),
                "loja": store_label(listing.store),
                "vendedor": listing.seller or listing.store,
            }
            for snapshot, listing in rows
        ]
    if not data:
        return pd.DataFrame()
    frame = pd.DataFrame(data)
    frame["data"] = pd.to_datetime(frame["data"])
    daily = frame.groupby(frame["data"].dt.date)["total"].min().reset_index()
    daily.columns = ["data", "menor total"]
    daily["data"] = pd.to_datetime(daily["data"])
    return daily.set_index("data")


def _badge(verdict: str) -> str:
    cls = {"legit": "b-legit", "attention": "b-attention", "avoid": "b-avoid"}.get(verdict, "b-new")
    return f'<span class="badge {cls}">{verdict_icon(verdict)} {html.escape(verdict_label(verdict))}</span>'


def _safe_url(value) -> str:
    """Só permite http/https em links e imagens vindos de scraping."""
    text = str(value or "").strip()
    return text if text.startswith(("http://", "https://")) else ""


def _deal_card(alert: dict) -> str:
    signals = alert.get("signals") or []
    explanations = [s for s in signals if s.get("explains") and int(s.get("risk", 0)) >= 0]
    warnings = [s for s in signals if int(s.get("risk", 0)) > 0 and not s.get("explains")]
    bullets = "".join(f"<li>✅ {html.escape(s['label'])}</li>" for s in explanations[:5])
    if not explanations:
        bullets = "<li>❔ Nenhum motivo legítimo identificado no anúncio.</li>"
    warn_html = ""
    if warnings:
        warn_html = (
            "<div class='meta' style='color:#fca5a5'>Atenção: "
            + ", ".join(html.escape(s["label"]) for s in warnings[:4])
            + "</div>"
        )
    image_url = _safe_url(alert.get("image_url"))
    image = (
        f"<img src='{html.escape(image_url, quote=True)}' width='76' style='border-radius:12px;float:right;margin-left:12px'>"
        if image_url
        else ""
    )
    status_color = {"sent": "#6ee7b7", "pending": "#fcd34d", "blocked": "#fca5a5", "failed": "#fca5a5"}.get(
        alert["status"], "#9fb0c9"
    )
    return f"""
    <div class="deal">
      {image}
      <h3>{html.escape(alert['product'])}</h3>
      <div>{_badge(alert['verdict'])} <span class="badge b-new">risco {alert['risk_score']}/100</span>
      <span class="badge" style="background:#172033;color:{status_color}">{html.escape(alert['status'])}</span></div>
      <div class="price">{money(alert['total'])}</div>
      <div class="meta">{html.escape(alert['store'])}
        {' · ' + html.escape(alert['seller']) if alert.get('seller') else ''}
        · {html.escape(alert['condition'])} · {html.escape(alert['rule'])}
      </div>
      <div class="meta"><b>{html.escape(alert['headline'])}</b></div>
      <ul>{bullets}</ul>
      {warn_html}
      <a href="{html.escape(_safe_url(alert.get('url')), quote=True)}" target="_blank">Abrir anúncio →</a>
    </div>
    """


def _run_collect(limit: int, category: str) -> None:
    with st.spinner("Coletando preços e investigando os descontos..."):
        report = collect(limit=limit, category=category or None, progress=None)
    if report.alerts_created:
        _flash(
            f"Coleta concluída: {report.offers_matched} ofertas compatíveis, "
            f"{report.alerts_created} alerta(s) criado(s), {report.alerts_sent} enviado(s).",
            "success",
        )
    else:
        _flash(
            f"Coleta concluída: {report.offers_matched} ofertas compatíveis, "
            f"{report.snapshots} snapshots. Nenhum alerta novo.",
            "warning" if report.errors else "success",
        )
    if report.errors:
        st.session_state["last_errors"] = report.errors[:20]
    st.rerun()


def _run_check() -> None:
    with st.spinner("Reavaliando últimos preços e enviando pendentes..."):
        with SessionLocal() as session:
            result = recheck_alerts(session)
            session.commit()
            dispatch = dispatch_pending(session)
            session.commit()
    _flash(
        f"{result['created']} alerta(s) avaliado(s), {dispatch.get('sent', 0)} enviado(s). "
        + (dispatch.get("reason") or ""),
        "success" if not dispatch.get("reason") else "warning",
    )
    st.rerun()


def _render_sidebar(products: list[dict]) -> None:
    with st.sidebar:
        st.markdown("### 📡 Revenda Radar")
        st.caption("iPhone · celulares · relógios · fones")
        st.divider()
        category = _category_filter()
        limit = st.slider("Produtos por coleta", 1, 31, 8)
        if st.button("🔄 Coletar agora", width="stretch", type="primary"):
            _run_collect(limit, category)
        if st.button("🔔 Verificar alertas", width="stretch"):
            _run_check()
        st.divider()
        if settings.telegram_bot_token:
            st.success("Telegram configurado")
        else:
            st.error("Telegram sem token")
        with SessionLocal() as session:
            chat_id = settings.telegram_chat_id or get_setting(session, "telegram_chat_id", "")
        st.caption(f"chat_id: {chat_id or 'ausente — envie /start ao bot'}")
        st.divider()
        st.caption(
            f"Alerta: {settings.price_drop_threshold*100:.0f}% abaixo da mediana · "
            f"cooldown {settings.alert_cooldown_hours}h"
        )
        st.caption(f"Banco: {settings.database_url}")


def _tab_offers(offers: list[dict], category: str) -> None:
    filtered = [o for o in offers if not category or o["category"] == category]
    if not filtered:
        st.info("Nenhuma oferta coletada ainda. Clique em **Coletar agora**.")
        return
    view = []
    for offer in filtered:
        view.append(
            {
                "Foto": offer.get("image_url"),
                "Produto": offer["product"],
                "Loja": offer["store_label"],
                "Vendedor": offer.get("seller") or "—",
                "Cond.": offer["condition_label"],
                "Total": offer["total"],
                "Mediana": offer.get("market_median"),
                "Abaixo": offer.get("below_pct"),
                "Risco": offer.get("risk_score"),
                "Leitura": offer["verdict_label"],
                "Anúncio": offer["url"],
                "Coletado": offer["captured_at"],
            }
        )
    frame = pd.DataFrame(view)
    st.dataframe(
        frame,
        width="stretch",
        hide_index=True,
        column_config={
            "Foto": st.column_config.ImageColumn("Foto"),
            "Total": st.column_config.NumberColumn("Total", format="R$ %.2f"),
            "Mediana": st.column_config.NumberColumn("Mediana", format="R$ %.2f"),
            "Abaixo": st.column_config.NumberColumn("Abaixo", format="%.0f%%"),
            "Risco": st.column_config.ProgressColumn("Risco", min_value=0, max_value=100, format="%d"),
            "Anúncio": st.column_config.LinkColumn("Anúncio", display_text="Abrir"),
            "Coletado": st.column_config.TextColumn("Coletado", width="small"),
        },
    )
    st.caption("“Abaixo” compara o total com a mediana das ofertas novas do mesmo produto. Risco é a investigação do motivo do desconto.")


def _tab_opportunities(alerts: list[dict]) -> None:
    deals = [
        alert
        for alert in alerts
        if alert["verdict"] in {"legit", "attention"} and alert["status"] != "blocked"
    ]
    if not deals:
        st.info("Nenhuma oportunidade com preço explicado ainda. Rode uma coleta de produtos diferentes.")
        return
    for alert in deals[:30]:
        st.markdown(_deal_card(alert), unsafe_allow_html=True)


def _tab_suspects(alerts: list[dict]) -> None:
    suspects = [
        alert
        for alert in alerts
        if alert["verdict"] == "avoid" or alert["status"] == "blocked"
    ]
    st.caption(
        "Preços muito abaixo do mercado sem motivo legítimo ficam aqui e NÃO são enviados "
        "como oferta. Confira o anúncio, o vendedor e a condição antes de comprar."
    )
    if not suspects:
        st.info("Nenhuma suspeita registrada.")
        return
    for alert in suspects[:30]:
        st.markdown(_deal_card(alert), unsafe_allow_html=True)


def _tab_history(products: list[dict]) -> None:
    if not products:
        st.info("Catálogo vazio.")
        return
    labels = {f"{p['name']} (#{p['id']})": p for p in products}
    choice = st.selectbox("Produto", list(labels), key="history_product")
    product = labels[choice]
    days = st.slider("Janela (dias)", 7, 120, 45, key="history_days")
    frame = _load_history(product["id"], days)
    if frame.empty:
        st.info("Ainda não há histórico para este produto.")
        return
    st.line_chart(frame, height=320)
    last = frame["menor total"].iloc[-1]
    minimum = frame["menor total"].min()
    col1, col2, col3 = st.columns(3)
    col1.metric("Último menor total", money(last))
    col2.metric("Mínimo da janela", money(minimum))
    col3.metric("Coletas (dias)", len(frame))
    st.dataframe(frame.tail(20), width="stretch")


def _tab_catalog(products: list[dict]) -> None:
    st.markdown("#### Produtos monitorados")
    frame = pd.DataFrame(
        [
            {
                "ID": p["id"],
                "Chave": p["key"],
                "Produto": p["name"],
                "Categoria": p["category_label"],
                "Busca": p["query"],
                "Alvo": p["target_price"],
                "Última coleta": p["last_collected"].strftime("%d/%m %H:%M") if p["last_collected"] else "nunca",
            }
            for p in products
        ]
    )
    st.dataframe(
        frame,
        width="stretch",
        hide_index=True,
        column_config={
            "Alvo": st.column_config.NumberColumn("Alvo", format="R$ %.2f"),
        },
    )
    st.divider()
    col1, col2 = st.columns(2)
    with col1:
        st.markdown("#### Definir preço-alvo")
        labels = {f"{p['name']} (#{p['id']})": p for p in products}
        if labels:
            choice = st.selectbox("Produto", list(labels), key="target_product")
            product = labels[choice]
            current = product["target_price"] or 0.0
            with st.form("target_form"):
                value = st.number_input("Preço-alvo (R$)", min_value=0.0, value=float(current), step=50.0)
                submitted = st.form_submit_button("Salvar alvo", width="stretch")
            if submitted:
                with SessionLocal() as session:
                    set_target(session, str(product["id"]), value or None)
                    session.commit()
                _flash(f"Alvo de {product['name']} atualizado para {money(value) if value else 'sem alvo'}.")
                st.rerun()
    with col2:
        st.markdown("#### Adicionar busca personalizada")
        with st.form("custom_form"):
            query = st.text_input("Busca (ex.: iphone 16 pro max 512gb)")
            category = st.selectbox("Categoria", CATEGORIES + ("other",))
            target = st.number_input("Preço-alvo opcional (R$)", min_value=0.0, value=0.0, step=50.0)
            submitted = st.form_submit_button("Adicionar e coletar", width="stretch")
        if submitted and query.strip():
            with SessionLocal() as session:
                product = add_custom_product(
                    session,
                    query.strip(),
                    category=category,
                    target_price=target or None,
                )
                session.commit()
                pid = product.id
            with st.spinner("Coletando a nova busca..."):
                report = collect(query=query.strip(), limit=1, send=True)
            _flash(f"Busca adicionada (#{pid}). {report.summary()}")
            st.rerun()


def _tab_config() -> None:
    st.markdown("#### Integrações")
    col1, col2 = st.columns(2)
    with col1:
        st.markdown("**Telegram**")
        st.code(f"Bot token: {mask_token(settings.telegram_bot_token)}")
        with SessionLocal() as session:
            chat_id = settings.telegram_chat_id or get_setting(session, "telegram_chat_id", "")
        st.code(f"chat_id: {chat_id or '(ausente)'}")
        if st.button("Descobrir chat_id", width="stretch"):
            chats = discover_chat_ids()
            if chats:
                with SessionLocal() as session:
                    save_setting(session, "telegram_chat_id", chats[0]["id"])
                    session.commit()
                _flash(f"chat_id salvo: {chats[0]['id']} ({chats[0]['name']}).")
            else:
                _flash("Nenhuma conversa. Envie /start para o bot e tente de novo.", "warning")
            st.rerun()
        if st.button("Enviar mensagem de teste", width="stretch"):
            client = TelegramClient()
            if not client.chat_id:
                with SessionLocal() as session:
                    client.chat_id = get_setting(session, "telegram_chat_id", "")
            ok, error = client.send_message("<b>Revenda Radar conectado!</b>")
            if ok:
                _flash("Mensagem de teste enviada.")
            else:
                _flash(f"Falha no Telegram: {error}", "error")
            st.rerun()
    with col2:
        st.markdown("**Regras e ambiente**")
        st.code(
            f"Queda p/ alertar: {settings.price_drop_threshold*100:.0f}%\n"
            f"Queda histórica: {settings.historical_drop_threshold*100:.0f}%\n"
            f"Mínimo de ofertas: {settings.min_offers_for_market}\n"
            f"Cooldown: {settings.alert_cooldown_hours}h\n"
            f"Investigação profunda: {'ligada' if settings.deep_check else 'desligada'}\n"
            f"Banco: {settings.database_url}"
        )
        st.caption(
            "O alerta só é enviado após a investigação do motivo do desconto. "
            "Ofertas com indícios de golpe/avaria ficam bloqueadas em Suspeitas."
        )
    if st.session_state.get("last_errors"):
        st.markdown("#### Últimos avisos de coleta")
        for error in st.session_state["last_errors"]:
            st.warning(error)


def main() -> None:
    _ensure_data()
    _show_flash()
    st.markdown(
        """
        <div class="hero">
          <h1>Revenda Radar</h1>
          <p>Monitor de iPhone, celulares, relógios digitais e fones — com investigação
          do motivo antes de cada alerta de preço abaixo do comum.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )
    products = _load_products()
    offers = _load_offers()
    alerts = _load_alerts()
    chat_ok = bool(settings.telegram_bot_token)
    deals = [a for a in alerts if a["verdict"] in {"legit", "attention"} and a["status"] != "blocked"]
    suspects = [a for a in alerts if a["verdict"] == "avoid" or a["status"] == "blocked"]
    best_discount = max((o["below_pct"] or 0) for o in offers) if offers else 0
    last_alert = alerts[0]["created_at"].strftime("%d/%m %H:%M") if alerts else "—"

    col1, col2, col3, col4, col5 = st.columns(5)
    col1.metric("Produtos", len(products))
    col2.metric("Ofertas", len(offers))
    col3.metric("Oportunidades", len(deals))
    col4.metric("Suspeitas", len(suspects))
    col5.metric("Maior desconto", f"{best_discount*100:.0f}%")
    st.caption(
        f"Telegram: {'pronto' if chat_ok else 'sem token'} · último alerta: {last_alert} · "
        f"catálogo: {len(CATALOG)} buscas"
    )

    _render_sidebar(products)
    category = st.session_state.get("category_filter", "Todos")
    category_key = "" if category == "Todos" else CATEGORIES[[category_label(c) for c in CATEGORIES].index(category)] if category in [category_label(c) for c in CATEGORIES] else ""

    tabs = st.tabs(["🔥 Ofertas", "🎯 Oportunidades", "🚩 Suspeitas", "📈 Histórico", "📦 Catálogo", "⚙️ Config"])
    with tabs[0]:
        _tab_offers(offers, category_key)
    with tabs[1]:
        _tab_opportunities(alerts)
    with tabs[2]:
        _tab_suspects(alerts)
    with tabs[3]:
        _tab_history(products)
    with tabs[4]:
        _tab_catalog(products)
    with tabs[5]:
        _tab_config()


main()
