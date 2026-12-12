# -*- coding: utf-8 -*-
"""Agendador simples (sem dependência externa).

Roda uma rodada de coleta a cada N minutos, em lotes, priorizando os produtos
coletados há mais tempo. Pensado para rodar em terminal ou via Agendador do
Windows/Task Scheduler.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime

from .collection import collect
from .config import settings
from .db import init_db

LOGGER = logging.getLogger("revenda.scheduler")


def setup_logging() -> None:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    logfile = settings.data_dir / "revenda.log"
    logging.basicConfig(
        level=getattr(logging, settings.log_level, logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[
            logging.FileHandler(logfile, encoding="utf-8"),
            logging.StreamHandler(),
        ],
    )
    # httpx/httpcore logam a URL completa em INFO. A URL da API do Telegram
    # carrega o token do bot (api.telegram.org/bot<token>/...), então esses
    # loggers nunca podem ficar em INFO: o token vazaria para o .log.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


def run_forever(
    *,
    interval_minutes: int = 60,
    batch_size: int | None = None,
    category: str | None = None,
) -> None:
    setup_logging()
    init_db()
    batch = batch_size or settings.collection_batch_size
    LOGGER.info("Agendador iniciado: a cada %s min, lote de %s produto(s)", interval_minutes, batch)
    while True:
        started = datetime.now()
        try:
            report = collect(limit=batch, category=category, progress=LOGGER.info)
            LOGGER.info("Rodada concluída: %s", report.summary())
            for error in report.errors[:10]:
                LOGGER.warning("Aviso: %s", error)
        except KeyboardInterrupt:
            LOGGER.info("Agendador interrompido")
            break
        except Exception:  # noqa: BLE001
            LOGGER.exception("Falha na rodada de coleta")
        elapsed = (datetime.now() - started).total_seconds()
        wait = max(5, interval_minutes * 60 - elapsed)
        LOGGER.info("Próxima rodada em %.0f s", wait)
        try:
            time.sleep(wait)
        except KeyboardInterrupt:
            LOGGER.info("Agendador interrompido")
            break
