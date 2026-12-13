# -*- coding: utf-8 -*-
"""Cliente Telegram e formatação HTML dos alertas."""
from __future__ import annotations

import html
import re
from dataclasses import dataclass
from typing import Any

import httpx

from .config import settings
from .display import condition_label, store_label, verdict_icon, verdict_label
from .pricing import money


@dataclass
class TelegramResult:
    ok: bool
    error: str = ""
    data: dict | None = None


class TelegramClient:
    def __init__(self, token: str | None = None, chat_id: str | None = None):
        self.token = (token if token is not None else settings.telegram_bot_token).strip()
        self.chat_id = (chat_id if chat_id is not None else settings.telegram_chat_id).strip()

    @property
    def api(self) -> str:
        return f"https://api.telegram.org/bot{self.token}"

    def get_me(self) -> TelegramResult:
        return self._call("getMe")

    def get_updates(self) -> TelegramResult:
        return self._call("getUpdates", params={"timeout": 0, "limit": 50})

    def send_message(self, text: str, *, chat_id: str | None = None) -> tuple[bool, str]:
        target = (chat_id or self.chat_id or "").strip()
        if not self.token:
            return False, "token do Telegram ausente"
        if not target:
            return False, "chat_id ausente"
        result = self._call(
            "sendMessage",
            data={
                "chat_id": target,
                "text": text,
                "parse_mode": "HTML",
                "disable_web_page_preview": "true",
            },
        )
        return result.ok, result.error

    def send_photo(
        self,
        photo: str,
        caption: str = "",
        *,
        chat_id: str | None = None,
    ) -> tuple[bool, str]:
        """Envia a foto do produto com a mensagem como legenda."""
        target = (chat_id or self.chat_id or "").strip()
        if not self.token:
            return False, "token do Telegram ausente"
        if not target:
            return False, "chat_id ausente"
        data = {
            "chat_id": target,
            "photo": photo,
            "parse_mode": "HTML",
        }
        if caption:
            data["caption"] = caption
        if photo.startswith(("http://", "https://")):
            downloaded = _download_photo(photo)
            if downloaded:
                content, content_type = downloaded
                extension = ".png" if "png" in content_type else ".jpg"
                data.pop("photo", None)
                result = self._call(
                    "sendPhoto",
                    data=data,
                    files={
                        "photo": (f"produto{extension}", content, content_type)
                    },
                )
                return result.ok, result.error
        result = self._call("sendPhoto", data=data)
        return result.ok, result.error

    def _call(self, method: str, **kwargs) -> TelegramResult:
        if not self.token:
            return TelegramResult(False, "token do Telegram ausente")
        try:
            with httpx.Client(timeout=25) as client:
                response = client.post(f"{self.api}/{method}", **kwargs)
            payload = response.json()
            if response.status_code == 200 and payload.get("ok"):
                return TelegramResult(True, "", payload.get("result"))
            description = payload.get("description") or response.text[:300]
            return TelegramResult(False, f"HTTP {response.status_code}: {description}")
        except Exception as exc:  # noqa: BLE001
            return TelegramResult(False, f"{type(exc).__name__}: {exc}")


def discover_chat_ids() -> list[dict]:
    client = TelegramClient()
    result = client.get_updates()
    if not result.ok:
        return []
    chats: dict[int, dict] = {}
    if isinstance(result.data, list):
        updates = result.data
    elif isinstance(result.data, dict):
        updates = result.data.get("result") or []
    else:
        updates = []
    for update in updates:
        for key in ("message", "edited_message", "channel_post", "my_chat_member"):
            message = update.get(key) or {}
            chat = message.get("chat") or {}
            if chat.get("id"):
                chats[chat["id"]] = {
                    "id": str(chat["id"]),
                    "type": chat.get("type"),
                    "name": chat.get("title")
                    or " ".join(filter(None, [chat.get("first_name"), chat.get("last_name")]))
                    or chat.get("username")
                    or "",
                }
    return list(chats.values())


PHOTO_CAPTION_LIMIT = 1000
MAX_PHOTO_BYTES = 8 * 1024 * 1024


def _download_photo(url: str) -> tuple[bytes, str] | None:
    """Baixa a imagem para enviar por upload (CDNs costumam bloquear o Telegram)."""
    try:
        with httpx.Client(
            timeout=20,
            follow_redirects=True,
            headers={"User-Agent": settings.user_agent},
        ) as client:
            response = client.get(url)
        if response.status_code >= 400 or not response.content:
            return None
        content_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
        if not content_type.startswith("image/"):
            return None
        if len(response.content) > MAX_PHOTO_BYTES:
            return None
        return response.content, content_type
    except Exception:  # noqa: BLE001 — imagem nunca derruba o envio do alerta
        return None


def photo_caption(message: str, limit: int = PHOTO_CAPTION_LIMIT) -> str | None:
    """Legenda segura para ``sendPhoto`` (limite do Telegram: 1024).

    Corta em uma quebra de linha para não deixar tag HTML aberta. Se não houver
    quebra razoável, devolve ``None`` e o chamador manda só texto.
    """
    if not message:
        return None
    if len(message) <= limit:
        return message
    cut = message.rfind("\n", 0, max(0, limit - 2))
    if cut < 200:
        return None
    return message[:cut].rstrip() + "\n…"


def format_status_message(
    *,
    items: int,
    offers_seen: int,
    new_offers: int,
    alerts_sent: int,
    alerts_blocked: int,
    discovered: list[str] | None = None,
    errors: list[str] | None = None,
) -> str:
    """Resumo de rodada enviado quando nenhum alerta real saiu."""
    lines = [
        "🔎 <b>Revenda Radar</b> — rodada concluída",
        f"📦 {items} produto(s) · {offers_seen} oferta(s) vista(s) · "
        f"{new_offers} nova(s)",
        f"🔔 Enviados: {alerts_sent} · suspeitas: {alerts_blocked}",
    ]
    if discovered:
        names = ", ".join(html.escape(name) for name in discovered[:5])
        lines.append(f"🆕 Modelo(s) novo(s): {names}")
    if alerts_sent == 0:
        lines.append("✅ Nenhuma oportunidade abaixo do mercado nesta rodada.")
    if errors:
        joined = "; ".join(errors[:3])
        lines.append("⚠️ " + html.escape(joined[:500]))
    return "\n".join(lines)


def format_alert_message(
    *,
    product: Any,
    listing: Any,
    snapshot: Any,
    stats: Any,
    decision: Any,
    investigation: Any,
) -> str:
    icon = verdict_icon(investigation.verdict)
    title = html.escape(product.name)
    store = html.escape(store_label(listing.store))
    seller = html.escape(listing.seller or "")
    condition = condition_label(listing.condition)
    total = float(snapshot.total or 0)
    price = float(snapshot.price or 0)

    lines = [
        f"{icon} <b>{html.escape(verdict_label(investigation.verdict).upper())}</b> "
        f"— risco {investigation.score}/100",
        f"<b>{title}</b>",
        f"<b>{money(total)}</b> total"
        + (f" (à vista {money(price)})" if abs(total - price) > 0.01 else ""),
        f"🏬 {store}" + (f" · {seller}" if seller else "") + f" · {html.escape(condition)}",
    ]
    if stats and stats.median:
        # O percentual desta linha é sempre relativo à mediana. Em regras como
        # mínimo histórico/preço-alvo, ``decision.discount`` usa outra
        # referência e não pode ser reaproveitado aqui.
        pct = (1 - total / float(stats.median)) * 100
        lines.append(
            f"📊 Mediana: {money(stats.median)} ({stats.count} ofertas / "
            f"{stats.stores} vendedores) · <b>{pct:.0f}% abaixo</b>"
        )
        if stats.minimum is not None and stats.maximum is not None:
            lines.append(
                f"📉 Faixa observada: {money(stats.minimum)} – {money(stats.maximum)}"
            )
    lines.append(f"🔎 {html.escape(decision.label)}")

    lines.append("")
    lines.append("<b>Por que está abaixo do comum:</b>")
    explanations = [s for s in investigation.signals if s.explains]
    if explanations:
        for signal in explanations[:6]:
            lines.append(f"✅ {html.escape(signal.label)}")
    else:
        lines.append("❔ Nenhum motivo legítimo identificado no anúncio.")

    warnings = [s for s in investigation.signals if s.risk > 0 and not s.explains]
    if warnings:
        lines.append("")
        lines.append("<b>Pontos de atenção:</b>")
        for signal in sorted(warnings, key=lambda s: s.risk, reverse=True)[:6]:
            lines.append(f"🚩 {html.escape(signal.label)}")

    context = [s for s in investigation.signals if s.risk <= 0 and not s.explains]
    if context:
        lines.append("")
        lines.append("<b>Contexto:</b>")
        for signal in context[:4]:
            lines.append(f"ℹ️ {html.escape(signal.label)}")
    if investigation.verdict == "avoid":
        lines.append("")
        lines.append("<b>Não trate como oferta antes de conferir o anúncio.</b>")

    details = []
    if getattr(snapshot, "coupon_discount", 0):
        details.append(f"cupom −{money(snapshot.coupon_discount)}")
    if getattr(snapshot, "shipping", None) is None:
        details.append("frete não cotado")
    elif float(snapshot.shipping) == 0:
        details.append("frete grátis")
    else:
        details.append(f"frete {money(snapshot.shipping)}")
    if getattr(snapshot, "tax", 0):
        details.append(f"imposto estimado {money(snapshot.tax)}")
    if details:
        lines.append("")
        lines.append("ℹ️ " + " · ".join(html.escape(item) for item in details))

    if listing.url:
        lines.append("")
        lines.append(f'<a href="{html.escape(listing.url, quote=True)}">Abrir anúncio</a>')

    return "\n".join(lines)


def mask_token(token: str) -> str:
    if not token:
        return "(não configurado)"
    if len(token) <= 12:
        return token[:3] + "***"
    return token[:6] + "…" + token[-4:]
