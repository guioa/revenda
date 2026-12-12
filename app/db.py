# -*- coding: utf-8 -*-
"""Engine SQLite, sessões e migrações leves."""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import settings


class Base(DeclarativeBase):
    pass


def make_engine(url: str | None = None, *, echo: bool = False) -> Engine:
    url = url or settings.database_url
    kwargs: dict = {"future": True, "echo": echo, "pool_pre_ping": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
    engine = create_engine(url, **kwargs)

    if url.startswith("sqlite"):

        @event.listens_for(engine, "connect")
        def _set_sqlite_pragma(dbapi_connection, _connection_record):  # noqa: ANN001
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return engine


def _ensure_data_dir(url: str | None = None) -> None:
    from urllib.parse import unquote

    url = url or settings.database_url
    if url.startswith("sqlite:///"):
        raw = unquote(url.replace("sqlite:///", "", 1))
        if raw and raw != ":memory:":
            Path(raw).expanduser().parent.mkdir(parents=True, exist_ok=True)


engine = make_engine()
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)

# Colunas adicionadas ao longo da vida do projeto (migração leve).
_EXTRA_COLUMNS = {
    "listings": {
        "seller": "VARCHAR(160)",
        "condition": "VARCHAR(30) DEFAULT 'unknown'",
        "image_url": "VARCHAR(600)",
        "extra": "TEXT",
    },
    "price_snapshots": {
        "product_id": "INTEGER",
        "coupon_code": "VARCHAR(80)",
        "tax": "NUMERIC(12, 2) DEFAULT 0",
        "available": "BOOLEAN DEFAULT 1",
    },
    "products": {
        "catalog_key": "VARCHAR(80)",
        "model_key": "VARCHAR(160)",
        "storage_gb": "INTEGER",
        "target_price": "NUMERIC(12, 2)",
    },
}


def _light_migrations(engine_: Engine) -> None:
    """Adiciona colunas ausentes em bancos antigos (SQLite apenas)."""
    if engine_.dialect.name != "sqlite":
        return
    with engine_.connect() as conn:
        tables = {
            row[0]
            for row in conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table'")
            )
        }
        for table, columns in _EXTRA_COLUMNS.items():
            if table not in tables:
                continue
            existing = {
                row[1] for row in conn.execute(text(f"PRAGMA table_info({table})"))
            }
            for name, ddl in columns.items():
                if name not in existing:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))
        conn.commit()


def init_db(engine_: Engine | None = None) -> Engine:
    target = engine_ or engine
    if target.dialect.name == "sqlite" and target.url.database:
        database = target.url.database
        if database and database != ":memory:":
            Path(database).expanduser().parent.mkdir(parents=True, exist_ok=True)
    else:
        _ensure_data_dir(str(target.url))
    from . import models  # noqa: F401  (registra as tabelas no metadata)

    Base.metadata.create_all(target)
    _light_migrations(target)
    return target


@contextmanager
def session_scope() -> Iterator[Session]:
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_setting(session: Session, key: str, default: str = "") -> str:
    from .models import Setting

    setting = session.get(Setting, key)
    return setting.value if setting is not None else default


def save_setting(session: Session, key: str, value: str) -> None:
    from .models import Setting

    setting = session.get(Setting, key)
    if setting is None:
        session.add(Setting(key=key, value=value))
    else:
        setting.value = value
    session.flush()


def db_stats(session: Session) -> dict:
    from .models import Alert, Listing, PriceSnapshot, Product, WatchItem

    return {
        "products": session.query(Product).count(),
        "watch_items": session.query(WatchItem).count(),
        "listings": session.query(Listing).count(),
        "snapshots": session.query(PriceSnapshot).count(),
        "alerts": session.query(Alert).count(),
    }
