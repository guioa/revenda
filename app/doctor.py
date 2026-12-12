# -*- coding: utf-8 -*-
"""Diagnóstico de banco, catálogo, Telegram e lojas."""
from __future__ import annotations

import time
from dataclasses import dataclass

from sqlalchemy import select

from .catalog import CATALOG
from .collectors import ALL_ADAPTERS, StoreBlocked, get_adapters
from .config import settings
from .db import SessionLocal, db_stats, init_db
from .models import Product
from .telegram import TelegramClient, mask_token


@dataclass
class Check:
    name: str
    ok: bool
    detail: str
    seconds: float = 0.0
    # Bloqueio anti-bot é temporário e não invalida o diagnóstico; aparece como
    # aviso para o usuário saber que aquela fonte ficou de fora na rodada.
    warning: bool = False


def run_doctor(*, live: bool = True) -> list[Check]:
    init_db()
    checks: list[Check] = []
    with SessionLocal() as session:
        stats = db_stats(session)
        products = session.query(Product).count()
    checks.append(
        Check(
            "Banco",
            True,
            f"{stats['products']} produtos, {stats['listings']} anúncios, "
            f"{stats['snapshots']} snapshots, {stats['alerts']} alertas",
        )
    )
    checks.append(Check("Catálogo", len(CATALOG) == 31, f"{len(CATALOG)} buscas curadas"))

    telegram = TelegramClient()
    if not telegram.token:
        checks.append(Check("Telegram", False, "REVENDA_TELEGRAM_BOT_TOKEN ausente"))
    else:
        result = telegram.get_me()
        if result.ok and isinstance(result.data, dict):
            checks.append(
                Check(
                    "Telegram",
                    True,
                    f"bot @{result.data.get('username')} · token {mask_token(telegram.token)} "
                    f"· chat_id {'configurado' if telegram.chat_id else 'ausente'}",
                )
            )
        else:
            checks.append(Check("Telegram", False, result.error))

    if settings.ml_access_token:
        checks.append(Check("Mercado Livre", True, "token configurado"))
    else:
        checks.append(Check("Mercado Livre", True, "opcional — sem token (adaptador desativado)"))

    if live:
        for adapter in get_adapters():
            started = time.monotonic()
            try:
                offers = adapter.search("iphone 13 128gb", limit=3)
                detail = f"{len(offers)} oferta(s)"
                if offers:
                    detail += f" · menor {min(float(o.price) for o in offers):.2f}"
                checks.append(
                    Check(
                        f"Loja {adapter.label}",
                        True,
                        detail,
                        round(time.monotonic() - started, 1),
                    )
                )
            except StoreBlocked as exc:
                checks.append(
                    Check(
                        f"Loja {adapter.label}",
                        True,
                        f"aviso: {exc}",
                        round(time.monotonic() - started, 1),
                        warning=True,
                    )
                )
            except Exception as exc:  # noqa: BLE001
                checks.append(
                    Check(
                        f"Loja {adapter.label}",
                        False,
                        f"{type(exc).__name__}: {exc}",
                        round(time.monotonic() - started, 1),
                    )
                )
    else:
        for adapter in get_adapters():
            checks.append(Check(f"Loja {adapter.label}", True, "não testada (--offline)"))

    return checks


def print_doctor(checks: list[Check]) -> None:
    for check in checks:
        if check.warning:
            icon = "AVISO"
        else:
            icon = "OK " if check.ok else "ERRO"
        seconds = f" ({check.seconds:.1f}s)" if check.seconds else ""
        print(f"[{icon}] {check.name}: {check.detail}{seconds}")
