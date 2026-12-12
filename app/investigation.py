# -*- coding: utf-8 -*-
"""Investigação do motivo de um preço estar abaixo do comum.

Antes de mandar qualquer alerta, o sistema levanta sinais no título, na
loja/vendedor, no preço relativo ao mercado, no histórico e — quando possível —
no texto da página do produto. O resultado é um risco de 0 a 100 e uma
explicação legível, que vai junto no alerta do Telegram.
"""
from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass, field
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

from .collectors.base import clean_text
from .config import settings as default_settings
from .matching import find_damage, normalize_title
from .pricing import discount_pct

TRUSTED_SELLERS = {
    "amazon",
    "amazon brasil",
    "kabum",
    "kabum!",
    "carrefour",
    "carrefour brasil",
    "magazine luiza",
    "magalu",
    "casas bahia",
    "fast shop",
    "fastshop",
    "apple",
    "apple store",
    "samsung",
    "samsung brasil",
    "iplace",
    "submarino",
    "americanas",
    "extra",
    "ponto frio",
    "pontofrio",
    "terabyte",
    "pichau",
    "girafa",
    "mercado livre",
    "mercado libre",
    "loja oficial",
}

TRUSTED_STORES = {
    "kabum",
    "carrefour",
    "amazon",
    "buscape",
    "zoom",
    "mercadolivre",
}

# (código, regex, rótulo, risco, explica o preço baixo?)
PAGE_RULES = [
    ("page_used", r"\b(produto|aparelho|celular|item)\s+usado\b|\bseminovo\b|\bsemi novo\b", "produto usado/seminovo", 32, True),
    ("page_refurb", r"\brecondicionado\b|\brefurbished\b|\brestaurado\b", "produto recondicionado", 26, True),
    ("page_openbox", r"\bvitrine\b|\bmostruario\b|\bopen box\b|\bproduto aberto\b|\bsem lacre\b", "open box / vitrine", 22, True),
    ("page_damage", r"tela trincada|tela quebrada|display trincado|com defeito|para pecas|sucata|sem face id", "avaria ou peça", 45, True),
    ("page_no_warranty", r"sem garantia|nao possui garantia|garantia nao|sem garantia do fabricante", "sem garantia", 16, False),
    ("page_no_invoice", r"sem nota fiscal|nao emite nota|nao acompanha nota fiscal|sem nf", "sem nota fiscal", 20, False),
    ("page_no_box", r"sem caixa|nao acompanha caixa|embalagem generica|nao acompanha acessorios", "sem caixa/acessórios", 8, False),
    ("page_imported", r"produto importado|importado da china|versao chinesa|global version", "produto importado", 12, True),
    ("page_plan", r"com plano|operadora|fidelidade|assinatura", "vinculado a plano/operadora", 22, False),
    ("page_clearance", r"liquidacao|queima de estoque|\boutlet\b|ultimas unidades|promocao relampago|black friday|cyber monday", "liquidação/outlet anunciado", -4, True),
    ("page_auction", r"\bleilao\b|\barrematacao\b", "leilão", 40, False),
    ("page_warranty_ok", r"garantia de \d+ dias|com garantia|garantia do fabricante", "garantia informada", -5, False),
    ("page_invoice_ok", r"com nota fiscal|nota fiscal inclusa|emite nota fiscal", "nota fiscal informada", -3, False),
]

TITLE_RULES = [
    ("used", r"\busado\b|\busada\b|\bseminovo\b|\bsemi novo\b", "produto usado/seminovo", 38, True),
    ("refurb", r"\brecondicionado\b|\brefurbished\b|\brestaurado\b", "produto recondicionado", 30, True),
    ("openbox", r"\bvitrine\b|\bmostruario\b|\bopen box\b|\bproduto aberto\b|\bsem lacre\b", "open box / vitrine", 26, True),
    ("damage", r"tela trincada|tela quebrada|display trincado|com defeito|para pecas|sucata|sem face id|bateria viciada", "avaria ou peça", 45, True),
    ("no_warranty", r"sem garantia|sem garantia do fabricante", "sem garantia", 14, False),
    ("no_invoice", r"sem nota fiscal|sem nf\b", "sem nota fiscal", 18, False),
    ("no_box", r"sem caixa|nao acompanha caixa|sem acessorios|nao acompanha carregador", "sem caixa/acessórios", 7, False),
    ("imported", r"importado|versao chinesa|global version|china version", "produto importado", 10, True),
    ("plan", r"com plano|operadora|fidelidade|assinatura", "vinculado a plano/operadora", 20, False),
    ("clearance", r"liquidacao|queima de estoque|\boutlet\b|ultimas unidades|promocao relampago|black friday|cyber monday", "liquidação/outlet anunciado", -4, True),
    ("auction", r"\bleilao\b|\barrematacao\b", "leilão", 38, False),
    ("coupon", r"\bcupom\b|\bno pix\b|\bpix\b|\bboleto\b|\bapp\b|primeira compra|assinante", "preço condicionado (cupom/Pix/app)", 8, True),
    ("bundle", r"\bkit\b|\bcombo\b|\bbrinde\b", "kit/combo (pode não ser o produto isolado)", 12, False),
]


@dataclass
class Signal:
    code: str
    label: str
    detail: str
    risk: int
    explains: bool

    def as_dict(self) -> dict:
        return {
            "code": self.code,
            "label": self.label,
            "detail": self.detail,
            "risk": self.risk,
            "explains": self.explains,
        }


@dataclass
class InvestigationResult:
    score: int
    verdict: str
    headline: str
    signals: list[Signal] = field(default_factory=list)
    deep_checked: bool = False

    @property
    def reasons(self) -> list[str]:
        return [signal.label for signal in self.signals]

    @property
    def explanations(self) -> list[str]:
        return [signal.label for signal in self.signals if signal.explains]

    @property
    def warnings(self) -> list[str]:
        return [signal.label for signal in self.signals if not signal.explains]

    def as_dict(self) -> dict:
        return {
            "score": self.score,
            "verdict": self.verdict,
            "headline": self.headline,
            "signals": [signal.as_dict() for signal in self.signals],
            "deep_checked": self.deep_checked,
        }


def _add_signal(signals: list[Signal], code: str, label: str, detail: str, risk: int, explains: bool) -> None:
    if any(signal.code == code for signal in signals):
        return
    signals.append(Signal(code, label, detail, int(risk), explains))


def investigate(
    *,
    product,
    listing,
    snapshot,
    stats,
    historical=None,
    page_text: str | None = None,
    deep_checked: bool = False,
) -> InvestigationResult:
    signals: list[Signal] = []
    title = listing.title or ""
    text_norm = normalize_title(title)
    total = float(snapshot.total or snapshot.price or 0)
    median = float(stats.median) if getattr(stats, "median", None) else None
    ratio = (total / median) if median else None

    for code, pattern, label, risk, explains in TITLE_RULES:
        if re.search(pattern, text_norm):
            _add_signal(signals, code, label, f"encontrado no título: “{label}”", risk, explains)

    damage = find_damage(title)
    if damage:
        _add_signal(
            signals,
            "damage_title",
            "avaria descrita no título",
            "termos: " + ", ".join(damage),
            30,
            True,
        )

    condition = (listing.condition or "unknown").lower()
    condition_code = {
        "used": "used",
        "refurbished": "refurb",
        "openbox": "openbox",
    }.get(condition)
    if condition_code and not any(signal.code == condition_code for signal in signals):
        label = {
            "used": "produto usado",
            "refurbished": "produto recondicionado",
            "openbox": "open box / vitrine",
        }[condition]
        _add_signal(
            signals,
            f"condition_{condition}",
            label,
            f"condição declarada: {condition}",
            30,
            True,
        )

    seller = clean_text(listing.seller or "")
    seller_low = seller.lower()
    store = (listing.store or "").lower()
    extra = listing.extra or {}

    trusted = False
    if seller_low and seller_low in TRUSTED_SELLERS:
        trusted = True
    if not seller and store in TRUSTED_STORES:
        trusted = True
    if extra.get("official_store_id") or extra.get("official"):
        trusted = True

    if trusted:
        _add_signal(
            signals,
            "trusted_seller",
            "loja/vendedor de confiança",
            f"vendedor: {seller or store}",
            -8,
            False,
        )
    elif seller:
        _add_signal(
            signals,
            "marketplace_seller",
            "vendedor de marketplace",
            f"vendedor: {seller} (não é a loja oficial)",
            10,
            False,
        )

    rating = _as_float(extra.get("rating"))
    rating_count = _as_int(extra.get("rating_count") or extra.get("sales"))
    if rating is not None and rating < 4.3:
        _add_signal(signals, "seller_rating", "reputação baixa do vendedor", f"nota {rating:.1f}", 14, False)
    if rating_count is not None and rating_count < 30:
        _add_signal(
            signals,
            "seller_history",
            "poucas vendas/avaliações",
            f"{rating_count} avaliações/vendas",
            8,
            False,
        )

    if store == "aliexpress" or extra.get("international"):
        _add_signal(
            signals,
            "international",
            "produto internacional",
            "importação: imposto estimado no total e garantia mais difícil",
            12,
            True,
        )

    if ratio is not None:
        if ratio < 0.40:
            _add_signal(
                signals,
                "extreme_floor",
                "preço muito abaixo do piso",
                f"{ratio * 100:.0f}% da mediana do mercado",
                46,
                False,
            )
        elif ratio < 0.55:
            _add_signal(
                signals,
                "price_floor",
                "preço bem abaixo do piso",
                f"{ratio * 100:.0f}% da mediana do mercado",
                28,
                False,
            )
        elif ratio < 0.85:
            _add_signal(
                signals,
                "below_market",
                "preço abaixo da mediana",
                f"{ratio * 100:.0f}% da mediana do mercado",
                8,
                False,
            )

    # Poucas ofertas deixam a mediana instável: o alerta continua, mas avisa que
    # a referência de mercado é fraca (ex.: iPhone 14 128GB com 3 ofertas).
    offer_count = int(getattr(stats, "count", 0) or 0)
    store_count = int(getattr(stats, "stores", 0) or 0)
    if median and 0 < offer_count < 5:
        _add_signal(
            signals,
            "thin_market",
            "poucas ofertas para comparar",
            f"{offer_count} ofertas / {store_count} vendedores",
            8,
            False,
        )

    if (
        historical
        and historical.minimum
        and historical.count >= 5
        and historical.span_hours >= 24
        and total <= historical.minimum
    ):
        _add_signal(
            signals,
            "historical_low",
            "mínima histórica",
            f"menor preço em {historical.count} coletas ao longo de "
            f"{historical.span_hours / 24:.0f} dia(s)",
            -4,
            False,
        )

    if page_text:
        page_norm = normalize_title(page_text[:120_000])
        for code, pattern, label, risk, explains in PAGE_RULES:
            if re.search(pattern, page_norm):
                _add_signal(
                    signals,
                    code,
                    label,
                    f"encontrado na página do produto: {label}",
                    risk,
                    explains,
                )
        if re.search(r"\bnota fiscal\b", page_norm) and not any(
            signal.code == "page_no_invoice" for signal in signals
        ):
            _add_signal(signals, "page_invoice_ok", "nota fiscal informada", "a página menciona nota fiscal", -3, False)

    # Se nada explica o desconto, isso por si só é um alerta.
    explaining = [signal for signal in signals if signal.explains]
    if ratio is not None and ratio < 0.88 and not explaining:
        _add_signal(
            signals,
            "unexplained",
            "motivo do desconto não identificado",
            "nenhuma liquidação, cupom, usado ou outro motivo foi encontrado",
            22,
            False,
        )

    score = 8 + sum(signal.risk for signal in signals)
    score = max(0, min(100, score))
    # Avaria declarada e preço no chão não são "atenção": são bloqueio, mesmo
    # que uma liquidação/cupom tente explicar o desconto.
    hard_block = any(
        signal.code in {"extreme_floor", "damage", "damage_title", "page_damage"}
        for signal in signals
    )
    if score >= 55 or hard_block:
        verdict = "avoid"
    elif score >= 25:
        verdict = "attention"
    else:
        verdict = "legit"

    positives = [s for s in signals if s.risk > 0 and not s.explains]
    explanations = [s for s in signals if s.explains]
    if verdict == "avoid":
        top = max(positives, key=lambda s: s.risk) if positives else (explanations[0] if explanations else None)
        headline = f"Suspeita: {top.label}" if top else "Suspeita: anúncio fora do padrão"
    elif verdict == "attention":
        top = max(positives, key=lambda s: s.risk) if positives else (explanations[0] if explanations else None)
        headline = f"Confira antes de comprar: {top.label}" if top else "Confira antes de comprar"
    else:
        if explanations:
            headline = f"Preço explicado: {explanations[0].label}"
        elif ratio is not None and ratio < 0.88:
            headline = "Desconto sem motivo aparente — confirme no anúncio"
        else:
            headline = "Sem sinais de irregularidade no anúncio"

    return InvestigationResult(
        score=int(score),
        verdict=verdict,
        headline=headline,
        signals=signals,
        deep_checked=deep_checked,
    )


ALLOWED_FETCH_DOMAINS = (
    "kabum.com.br",
    "carrefour.com.br",
    "aliexpress.com",
    "buscape.com.br",
    "zoom.com.br",
    "amazon.com.br",
    "mercadolivre.com.br",
    "mercadolibre.com",
)


def _is_allowed_fetch_url(url: str) -> bool:
    """Só busca páginas https das lojas monitoradas (evita SSRF)."""
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    if parsed.scheme != "https":
        return False
    host = (parsed.hostname or "").lower().rstrip(".")
    if not host:
        return False
    try:
        ipaddress.ip_address(host)
        return False  # IP literal (inclusive rede interna/loopback)
    except ValueError:
        pass
    return any(host == domain or host.endswith("." + domain) for domain in ALLOWED_FETCH_DOMAINS)


def fetch_page_text(url: str, *, timeout: float | None = None) -> str | None:
    """Baixa a página do produto e devolve texto visível (ou None)."""
    if not _is_allowed_fetch_url(url):
        return None
    try:
        with httpx.Client(
            headers={
                "User-Agent": default_settings.user_agent,
                "Accept-Language": "pt-BR,pt;q=0.9",
            },
            follow_redirects=True,
            timeout=timeout or min(18.0, default_settings.http_timeout),
        ) as client:
            response = client.get(url)
        # O redirecionamento também precisa continuar dentro da allowlist.
        if not _is_allowed_fetch_url(str(response.url)):
            return None
        if response.status_code >= 400:
            return None
        soup = BeautifulSoup(response.text, "lxml")
        for tag in soup(["script", "style", "noscript", "svg", "nav", "footer", "header"]):
            tag.decompose()
        text = soup.get_text(" ", strip=True)
        return " ".join(text.split())[:120_000]
    except Exception:  # noqa: BLE001 — investigação nunca deve derrubar a coleta
        return None


def summarize_for_alert(result: InvestigationResult) -> str:
    if not result.signals:
        return "Nenhum sinal relevante encontrado no anúncio."
    lines = []
    for signal in sorted(result.signals, key=lambda s: abs(s.risk), reverse=True):
        icon = "✅" if signal.explains and signal.risk >= 0 else ("🚩" if signal.risk > 0 else "ℹ️")
        lines.append(f"{icon} {signal.label}")
    return "\n".join(lines[:7])


def _as_float(value) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _as_int(value) -> int | None:
    try:
        return int(float(value)) if value is not None else None
    except (TypeError, ValueError):
        return None
