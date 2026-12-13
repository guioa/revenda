# -*- coding: utf-8 -*-
"""Configuração central do Revenda Radar.

Todas as variáveis podem ser definidas no arquivo ``.env`` na raiz do projeto.
Nunca commite o ``.env``: ele contém o token do Telegram.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _str(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def _bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "sim", "on"}


@dataclass(frozen=True)
class Settings:
    base_dir: Path
    data_dir: Path
    database_url: str
    telegram_bot_token: str
    telegram_chat_id: str
    user_agent: str
    http_timeout: float
    price_drop_threshold: float
    historical_drop_threshold: float
    min_offers_for_market: int
    min_stores_for_market: int
    alert_cooldown_hours: int
    market_window_days: int
    history_window_days: int
    collection_batch_size: int
    request_delay: float
    import_tax_rate: float
    import_icms_rate: float
    ml_access_token: str
    deep_check: bool
    max_deep_check_per_run: int
    discovery_enabled: bool
    discovery_interval_minutes: int
    discovery_max_new: int
    discovery_max_products: int
    discovery_queries_per_run: int
    log_level: str

    @property
    def db_path(self) -> Path | None:
        if self.database_url.startswith("sqlite:///"):
            raw = self.database_url.replace("sqlite:///", "", 1)
            return Path(raw)
        return None


def load_settings() -> Settings:
    data_dir = Path(_str("REVENDA_DATA_DIR", str(BASE_DIR / "data"))).expanduser()
    database_url = _str("REVENDA_DATABASE_URL", "")
    if not database_url:
        database_url = f"sqlite:///{(data_dir / 'revenda.db').as_posix()}"
    return Settings(
        base_dir=BASE_DIR,
        data_dir=data_dir,
        database_url=database_url,
        telegram_bot_token=_str("REVENDA_TELEGRAM_BOT_TOKEN"),
        telegram_chat_id=_str("REVENDA_TELEGRAM_CHAT_ID"),
        user_agent=_str(
            "REVENDA_USER_AGENT",
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        ),
        http_timeout=_float("REVENDA_HTTP_TIMEOUT", 30.0),
        price_drop_threshold=_float("REVENDA_PRICE_DROP_THRESHOLD", 0.15),
        historical_drop_threshold=_float("REVENDA_HISTORICAL_DROP_THRESHOLD", 0.20),
        min_offers_for_market=_int("REVENDA_MIN_OFFERS", 3),
        min_stores_for_market=_int("REVENDA_MIN_STORES", 2),
        alert_cooldown_hours=_int("REVENDA_ALERT_COOLDOWN_HOURS", 12),
        market_window_days=_int("REVENDA_MARKET_WINDOW_DAYS", 30),
        history_window_days=_int("REVENDA_HISTORY_WINDOW_DAYS", 90),
        collection_batch_size=_int("REVENDA_BATCH_SIZE", 8),
        request_delay=_float("REVENDA_REQUEST_DELAY", 0.8),
        import_tax_rate=_float("REVENDA_IMPORT_TAX_RATE", 0.20),
        import_icms_rate=_float("REVENDA_IMPORT_ICMS_RATE", 0.17),
        ml_access_token=_str("REVENDA_ML_ACCESS_TOKEN"),
        deep_check=_bool("REVENDA_DEEP_CHECK", True),
        max_deep_check_per_run=_int("REVENDA_MAX_DEEP_CHECK_PER_RUN", 12),
        discovery_enabled=_bool("REVENDA_DISCOVERY", True),
        discovery_interval_minutes=_int("REVENDA_DISCOVERY_INTERVAL_MINUTES", 360),
        discovery_max_new=_int("REVENDA_DISCOVERY_MAX_NEW", 2),
        discovery_max_products=_int("REVENDA_DISCOVERY_MAX_PRODUCTS", 40),
        discovery_queries_per_run=_int("REVENDA_DISCOVERY_QUERIES", 3),
        log_level=_str("REVENDA_LOG_LEVEL", "INFO").upper(),
    )


settings = load_settings()
