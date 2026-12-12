# -*- coding: utf-8 -*-
import pytest

from app.db import Base, get_setting, make_engine, save_setting
from app.telegram import TelegramClient, TelegramResult, discover_chat_ids, mask_token
from sqlalchemy import inspect
from sqlalchemy.orm import sessionmaker


def test_schema_creation():
    engine = make_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    tables = set(inspect(engine).get_table_names())
    expected = {
        "products",
        "watch_items",
        "listings",
        "price_snapshots",
        "investigations",
        "alerts",
        "coupons",
        "settings",
        "store_errors",
    }
    assert expected.issubset(tables)
    engine.dispose()


def test_settings_roundtrip(session):
    save_setting(session, "telegram_chat_id", "12345")
    session.commit()
    assert get_setting(session, "telegram_chat_id") == "12345"
    assert get_setting(session, "missing", "fallback") == "fallback"


def test_telegram_without_token():
    client = TelegramClient(token="", chat_id="")
    ok, error = client.send_message("teste")
    assert ok is False
    assert "token" in error


def test_discover_chat_ids_accepts_list_result(monkeypatch):
    payload = [
        {
            "message": {
                "chat": {"id": 12345, "type": "private", "first_name": "Gui", "last_name": "A"},
            }
        },
        {"message": {"chat": {"id": -100, "type": "channel", "title": "Canal"}}},
    ]
    monkeypatch.setattr(
        TelegramClient,
        "get_updates",
        lambda self: TelegramResult(True, "", payload),
    )
    chats = discover_chat_ids()
    assert {chat["id"] for chat in chats} == {"12345", "-100"}
    assert chats[0]["name"] in {"Gui A", "Canal"}


def test_mask_token():
    assert mask_token("") == "(não configurado)"
    assert mask_token("123") == "123***"
    fake_token = "123456789:AAHfakeTOKENvalue_for_tests"
    assert mask_token(fake_token).startswith("123456")
    assert "***" not in mask_token(fake_token)
