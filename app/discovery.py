# -*- coding: utf-8 -*-
"""Descoberta de modelos fora do catálogo curado.

Percorre buscas amplas por categoria, interpreta os títulos com padrões
conservadores (marca + modelo + capacidade/tamanho) e adiciona ao catálogo
apenas modelos que aparecem com pelo menos dois vendedores distintos.

A ideia é expandir o monitor devagar e sem lixo: título ambíguo, acessório,
peça, usado ou avaria nunca vira produto novo. O catálogo descoberto fica com
``catalog_key`` começando em ``auto-`` e pode ser removido sem afetar os 31
produtos curados (``sync_catalog`` só mexe nos itens do catálogo fixo).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from .collectors import Offer, StoreAdapter, get_adapters
from .config import Settings, settings as default_settings
from .matching import (
    LEADING_ACCESSORY_RE,
    MIN_PRICE_BY_CATEGORY,
    PART_TOKENS,
    _token_hits,
    accessory_tokens,
    find_damage,
    mm_values,
    normalize_title,
    storage_values,
)
from .models import Product, WatchItem, utcnow

# Buscas amplas: cada rodada pega algumas e gira o cursor. Não são buscas de
# produto exato — servem para descobrir modelos que ainda não estão no catálogo.
DISCOVERY_QUERIES: tuple[tuple[str, str], ...] = (
    ("iphone 256gb", "iphone"),
    ("iphone 128gb", "iphone"),
    ("galaxy s 256gb", "phone"),
    ("galaxy a 128gb", "phone"),
    ("moto g 256gb", "phone"),
    ("moto edge", "phone"),
    ("redmi note", "phone"),
    ("poco", "phone"),
    ("realme", "phone"),
    ("apple watch", "smartwatch"),
    ("galaxy watch", "smartwatch"),
    ("amazfit", "smartwatch"),
    ("garmin", "smartwatch"),
    ("airpods", "headphone"),
    ("galaxy buds", "headphone"),
    ("jbl tune", "headphone"),
    ("sony wh-1000", "headphone"),
    ("qcy", "headphone"),
)

DISCOVERY_STORES = ("kabum", "carrefour", "buscape", "zoom")

# --- leitura de títulos -------------------------------------------------

IPHONE_RE = re.compile(r"\biphone\s+(\d{1,2})(e)?\s*(pro max|pro|plus|mini|air)?\b")
GALAXY_S_RE = re.compile(r"\bgalaxy\s+s\s*(\d{1,2})\s*(ultra|plus|fe)?\b")
GALAXY_A_RE = re.compile(r"\bgalaxy\s+a\s*(\d{1,2})\b")
GALAXY_M_RE = re.compile(r"\bgalaxy\s+m\s*(\d{1,2})\b")
MOTO_EDGE_RE = re.compile(r"\bmoto\s+edge\s*(\d{1,2})\s*(pro|fusion|neo|ultra)?\b")
MOTO_G_RE = re.compile(r"\bmoto\s+g\s*(\d{1,2})\s*(power|plus)?\b")
REDMI_NOTE_RE = re.compile(r"\bredmi\s+note\s*(\d{1,2})\s*(pro plus|pro|plus|s)?\b")
REDMI_RE = re.compile(r"\bredmi\s+(\d{1,2})(c)?\s*(pro plus|pro|plus)?\b")
POCO_RE = re.compile(r"\bpoco\s+([a-z]\d{1,2})\s*(pro)?\b")
REALME_RE = re.compile(
    r"\brealme\s+(note\s*\d{1,2}|c\d{1,2}|narzo\s*\d{1,2}|\d{1,2})\s*(pro plus|pro|plus)?\b"
)
APPLE_WATCH_RE = re.compile(r"\bapple\s+watch\s+(series\s*\d{1,2}|se\s*\d?|ultra\s*\d?)\b")
GALAXY_WATCH_RE = re.compile(r"\bgalaxy\s+watch\s*(?:(\d{1,2})\s*(classic|fe)?|(ultra))\b")
AMAZFIT_RE = re.compile(
    r"\bamazfit\s+(gts\s*\d{1,2}|gtr\s*\d{1,2}|bip\s*\d{1,2}|t\s*rex\s*\d?|active\s*\d?|balance|pop\s*\d?)\b"
)
GARMIN_RE = re.compile(
    r"\bgarmin\s+(forerunner\s*\d{3}|venu\s*\d?(?:\s*plus)?|fenix\s*\d?|instinct\s*\d?|"
    r"vivoactive\s*\d?|epix(?:\s*pro)?)\b"
)
AIRPODS_RE = re.compile(r"\bairpods\s*(pro|max)?\s*(\d{1,2})?\b")
BUDS_RE = re.compile(r"\bgalaxy\s+buds\s*(\d{1,2})?\s*(pro|fe|live)?\b")
JBL_RE = re.compile(r"\bjbl\s+(tune|live|tour)\s*([a-z0-9]{2,8})\b")
SONY_RE = re.compile(r"\bsony\s+(wh|wf)\s*-?\s*1000\s*xm\s*(\d{1,2})\b")
QCY_RE = re.compile(r"\bqcy\s+([a-z]\d{1,3})\b")
EDIFIER_RE = re.compile(r"\bedifier\s+((?:w|wh)[a-z0-9]{2,8})\b")
BEATS_RE = re.compile(r"\bbeats\s+(studio|solo|fit|powerbeats|flex)\s*(pro)?\s*(\d{1,2})?\b")

PRETTY = {
    "5g": "5G",
    "4g": "4G",
    "fe": "FE",
    "se": "SE",
    "nfc": "NFC",
    "usb-c": "USB-C",
    "bt": "BT",
    "nc": "NC",
    "anc": "ANC",
    "gts": "GTS",
    "gtr": "GTR",
    "bip": "BIP",
}


def _pretty(text: str) -> str:
    parts = []
    for token in (text or "").split():
        parts.append(PRETTY.get(token, token.capitalize()))
    return " ".join(parts)


def _single_storage(text: str) -> int | None:
    values = storage_values(text)
    return next(iter(values)) if len(values) == 1 else None


def _single_mm(text: str) -> int | None:
    values = mm_values(text)
    return next(iter(values)) if len(values) == 1 else None


@dataclass(frozen=True)
class Candidate:
    name: str
    model_key: str
    category: str
    query: str
    storage_gb: int | None = None


def _phone(
    brand_model: str,
    model_key: str,
    norm: str,
    *,
    category: str = "phone",
) -> Candidate | None:
    storage = _single_storage(norm)
    if storage is None:
        return None
    return Candidate(
        name=f"{brand_model} {storage}GB",
        model_key=model_key,
        category=category,
        query=f"{model_key} {storage}gb",
        storage_gb=storage,
    )


def _watch(brand_model: str, model_key: str, norm: str) -> Candidate | None:
    size = _single_mm(norm)
    if size is None:
        return None
    return Candidate(
        name=f"{brand_model} {size}mm",
        model_key=model_key,
        category="smartwatch",
        query=f"{model_key} {size}mm",
    )


def _audio(brand_model: str, model_key: str) -> Candidate:
    return Candidate(
        name=brand_model,
        model_key=model_key,
        category="headphone",
        query=model_key,
    )


def parse_candidate(title: str) -> Candidate | None:
    """Interpreta um título de anúncio. Devolve ``None`` quando é ambíguo."""
    norm = normalize_title(title)
    if not norm:
        return None
    if LEADING_ACCESSORY_RE.search(norm):
        return None
    if _token_hits(accessory_tokens(), norm) or _token_hits(PART_TOKENS, norm):
        return None
    if find_damage(title):
        return None

    match = IPHONE_RE.search(norm)
    if match:
        number, e, edition = match.group(1), match.group(2) or "", match.group(3) or ""
        suffix = f"{number}{e}"
        model_key = f"iphone {suffix} {edition}".strip()
        display = f"iPhone {suffix} {_pretty(edition)}".strip()
        return _phone(f"Apple {display}", model_key, norm, category="iphone")

    match = GALAXY_S_RE.search(norm)
    if match:
        edition = match.group(2) or ""
        model_key = f"galaxy s{match.group(1)} {edition}".strip()
        return _phone(f"Samsung {_pretty(model_key)}", model_key, norm)

    match = GALAXY_A_RE.search(norm)
    if match:
        model_key = f"galaxy a{match.group(1)}"
        return _phone(f"Samsung {_pretty(model_key)}", model_key, norm)

    match = GALAXY_M_RE.search(norm)
    if match:
        model_key = f"galaxy m{match.group(1)}"
        return _phone(f"Samsung {_pretty(model_key)}", model_key, norm)

    match = MOTO_EDGE_RE.search(norm)
    if match:
        suffix = match.group(2) or ""
        model_key = f"moto edge {match.group(1)} {suffix}".strip()
        return _phone(f"Motorola {_pretty(model_key)}", model_key, norm)

    match = MOTO_G_RE.search(norm)
    if match:
        suffix = match.group(2) or ""
        model_key = f"moto g{match.group(1)} {suffix}".strip()
        return _phone(f"Motorola {_pretty(model_key)}", model_key, norm)

    match = REDMI_NOTE_RE.search(norm)
    if match:
        edition = match.group(2) or ""
        model_key = f"redmi note {match.group(1)} {edition}".strip()
        return _phone(f"Xiaomi {_pretty(model_key)}", model_key, norm)

    match = REDMI_RE.search(norm)
    if match:
        c = match.group(2) or ""
        edition = match.group(3) or ""
        model_key = f"redmi {match.group(1)}{c} {edition}".strip()
        return _phone(f"Xiaomi {_pretty(model_key)}", model_key, norm)

    match = POCO_RE.search(norm)
    if match:
        edition = match.group(2) or ""
        model_key = f"poco {match.group(1)} {edition}".strip()
        return _phone(f"Xiaomi {_pretty(model_key)}", model_key, norm)

    match = REALME_RE.search(norm)
    if match:
        edition = match.group(2) or ""
        model_key = f"realme {match.group(1)} {edition}".strip()
        return _phone(f"Realme {_pretty(match.group(1))} {_pretty(edition)}".strip(), model_key, norm)

    match = APPLE_WATCH_RE.search(norm)
    if match:
        variant = " ".join(match.group(1).split())
        model_key = f"apple watch {variant}"
        return _watch(f"Apple Watch {_pretty(variant)}", model_key, norm)

    match = GALAXY_WATCH_RE.search(norm)
    if match:
        if match.group(3):
            variant = "ultra"
        else:
            variant = f"{match.group(1)} {match.group(2) or ''}".strip()
        model_key = f"galaxy watch {variant}"
        return _watch(f"Samsung {_pretty(model_key)}", model_key, norm)

    match = AMAZFIT_RE.search(norm)
    if match:
        variant = " ".join(match.group(1).split())
        model_key = f"amazfit {variant}"
        return Candidate(
            name=_pretty(model_key),
            model_key=model_key,
            category="smartwatch",
            query=model_key,
        )

    match = GARMIN_RE.search(norm)
    if match:
        variant = " ".join(match.group(1).split())
        model_key = f"garmin {variant}"
        return Candidate(
            name=_pretty(model_key),
            model_key=model_key,
            category="smartwatch",
            query=model_key,
        )

    match = AIRPODS_RE.search(norm)
    if match and (match.group(1) or match.group(2)):
        variant = f"{match.group(1) or ''} {match.group(2) or ''}".strip()
        model_key = f"airpods {variant}"
        return _audio(f"Apple AirPods {_pretty(variant)}", model_key)

    match = BUDS_RE.search(norm)
    if match and (match.group(1) or match.group(2)):
        variant = f"{match.group(1) or ''} {match.group(2) or ''}".strip()
        model_key = f"galaxy buds {variant}"
        return _audio(f"Samsung {_pretty(model_key)}", model_key)

    match = JBL_RE.search(norm)
    if match:
        token = match.group(2).upper() if any(ch.isdigit() for ch in match.group(2)) else _pretty(match.group(2))
        model_key = f"jbl {match.group(1)} {match.group(2)}"
        return _audio(f"JBL {_pretty(match.group(1))} {token}", model_key)

    match = SONY_RE.search(norm)
    if match:
        model_key = f"sony {match.group(1)}-1000xm{match.group(2)}"
        return _audio(f"Sony {match.group(1).upper()}-1000XM{match.group(2)}", model_key)

    match = QCY_RE.search(norm)
    if match:
        model_key = f"qcy {match.group(1)}"
        return _audio(f"QCY {match.group(1).upper()}", model_key)

    match = EDIFIER_RE.search(norm)
    if match:
        model_key = f"edifier {match.group(1)}"
        return _audio(f"Edifier {match.group(1).upper()}", model_key)

    match = BEATS_RE.search(norm)
    if match:
        variant = f"{match.group(1)} {match.group(2) or ''} {match.group(3) or ''}".strip()
        model_key = f"beats {variant}"
        return _audio(f"Beats {_pretty(variant)}", model_key)

    return None


# --- descoberta ---------------------------------------------------------

@dataclass
class DiscoveryReport:
    queries: list[str] = field(default_factory=list)
    scanned: int = 0
    candidates: int = 0
    added: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


@dataclass
class _Seen:
    candidate: Candidate
    sellers: set[str] = field(default_factory=set)
    stores: set[str] = field(default_factory=set)
    offers: int = 0


def auto_product_count(session: Session) -> int:
    rows = session.scalars(
        select(Product).where(Product.catalog_key.like("auto-%"))
    ).all()
    return len(rows)


def _existing(session: Session) -> tuple[set[str], set[tuple[str, int | None]]]:
    names: set[str] = set()
    model_storage: set[tuple[str, int | None]] = set()
    for product in session.scalars(select(Product)).all():
        names.add(normalize_title(product.name))
        if product.model_key:
            model_storage.add((normalize_title(product.model_key), product.storage_gb))
    return names, model_storage


def _pick_queries(session: Session, per_run: int) -> list[tuple[str, str]]:
    from .db import get_setting, save_setting

    per_run = max(1, min(per_run, len(DISCOVERY_QUERIES)))
    try:
        cursor = int(get_setting(session, "discovery_cursor", "0") or 0)
    except ValueError:
        cursor = 0
    chosen = [DISCOVERY_QUERIES[(cursor + i) % len(DISCOVERY_QUERIES)] for i in range(per_run)]
    save_setting(session, "discovery_cursor", str((cursor + per_run) % len(DISCOVERY_QUERIES)))
    return chosen


def discover_new_products(
    session: Session,
    *,
    adapters: list[StoreAdapter] | None = None,
    settings: Settings | None = None,
) -> DiscoveryReport:
    cfg = settings or default_settings
    report = DiscoveryReport()
    if not cfg.discovery_enabled:
        return report

    if adapters is None:
        adapters = get_adapters(only=list(DISCOVERY_STORES))
    max_new = max(0, cfg.discovery_max_new)
    if max_new == 0:
        return report
    if auto_product_count(session) >= cfg.discovery_max_products:
        report.errors.append("limite de produtos automáticos atingido")
        return report

    queries = _pick_queries(session, cfg.discovery_queries_per_run)
    report.queries = [query for query, _hint in queries]

    seen: dict[str, _Seen] = {}
    for query, _hint in queries:
        for adapter in adapters:
            try:
                offers: list[Offer] = adapter.search(query, limit=30)
            except Exception as exc:  # noqa: BLE001 — uma loja não para a descoberta
                report.errors.append(f"{adapter.name}: {type(exc).__name__}: {exc}")
                continue
            for offer in offers:
                report.scanned += 1
                if not offer.available:
                    continue
                if (offer.condition or "unknown") != "new":
                    continue
                candidate = parse_candidate(offer.title)
                if candidate is None:
                    continue
                floor = MIN_PRICE_BY_CATEGORY.get(candidate.category, 0.0)
                if float(offer.price or 0) < floor:
                    continue
                key = normalize_title(candidate.name)
                item = seen.get(key)
                if item is None:
                    item = seen[key] = _Seen(candidate)
                seller = normalize_title(offer.seller or offer.store) or offer.store
                item.sellers.add(seller)
                item.stores.add(offer.store)
                item.offers += 1

    report.candidates = len(seen)
    existing_names, existing_model_storage = _existing(session)
    ranked = sorted(seen.items(), key=lambda row: (-len(row[1].sellers), row[0]))

    for key, item in ranked:
        if len(report.added) >= max_new:
            break
        if key in existing_names:
            continue
        candidate = item.candidate
        if candidate.storage_gb is not None:
            if (candidate.model_key, candidate.storage_gb) in existing_model_storage:
                continue
        # Exige mais de um vendedor (ou pelo menos 4 ofertas em 2 lojas) para
        # não transformar um anúncio isolado de marketplace em "produto".
        if len(item.sellers) < 2 and not (len(item.stores) >= 2 and item.offers >= 4):
            continue

        slug = re.sub(r"[^a-z0-9]+", "-", key).strip("-")[:70]
        catalog_key = f"auto-{slug}"
        if session.scalars(
            select(Product).where(Product.catalog_key == catalog_key)
        ).first():
            continue

        product = Product(
            catalog_key=catalog_key,
            name=candidate.name,
            normalized=normalize_title(candidate.name),
            model_key=candidate.model_key,
            category=candidate.category,
            storage_gb=candidate.storage_gb,
            is_active=True,
        )
        session.add(product)
        session.flush()
        session.add(
            WatchItem(product_id=product.id, query=candidate.query, is_active=True)
        )
        report.added.append(candidate.name)
        existing_names.add(key)
        if candidate.storage_gb is not None:
            existing_model_storage.add((candidate.model_key, candidate.storage_gb))

    session.flush()
    return report


def discovery_due(session: Session, settings: Settings | None = None) -> bool:
    from datetime import datetime, timedelta

    from .db import get_setting

    cfg = settings or default_settings
    if not cfg.discovery_enabled:
        return False
    raw = get_setting(session, "last_discovery_at", "")
    if not raw:
        return True
    try:
        last = datetime.fromisoformat(raw)
    except ValueError:
        return True
    return utcnow() - last >= timedelta(minutes=cfg.discovery_interval_minutes)
