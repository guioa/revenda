# -*- coding: utf-8 -*-
"""CLI do Revenda Radar (``revenda ...``)."""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from sqlalchemy import select

from . import __version__
from .alerts import dispatch_pending, recheck_alerts
from .catalog import (
    CATALOG,
    CATEGORIES,
    add_custom_product,
    find_product,
    list_products,
    set_target,
    sync_catalog,
)
from .collection import collect, latest_offers
from .config import settings
from .db import SessionLocal, get_setting, init_db, save_setting
from .display import category_label, condition_label, money, store_label, verdict_label
from .doctor import print_doctor, run_doctor
from .models import Alert, Product, WatchItem
from .search import search_all
from .telegram import TelegramClient, discover_chat_ids, mask_token


def _utf8() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


def _table(headers: list[str], rows: list[list], *, widths: list[int] | None = None) -> str:
    rows = [[("" if cell is None else str(cell)) for cell in row] for row in rows]
    widths = widths or [max(len(header), *(len(row[i]) for row in rows)) if rows else len(header) for i, header in enumerate(headers)]
    lines = []
    header_line = "  ".join(header[:width].ljust(width) for header, width in zip(headers, widths))
    lines.append(header_line)
    lines.append("  ".join("-" * width for width in widths))
    for row in rows:
        lines.append(
            "  ".join(cell[:width].ljust(width) for cell, width in zip(row, widths))
        )
    return "\n".join(lines)


def cmd_init(args: argparse.Namespace) -> int:
    init_db()
    with SessionLocal() as session:
        count = sync_catalog(session)
        session.commit()
    print(f"Banco pronto em {settings.database_url}")
    print(f"Catálogo sincronizado: {count} buscas ({', '.join(f'{k}: {v}' for k, v in _category_counts().items())})")
    print("Próximo passo: revenda collect --limit 5   (ou revenda dashboard)")
    return 0


def _category_counts() -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in CATALOG:
        counts[item.category] = counts.get(item.category, 0) + 1
    return counts


def cmd_catalog(args: argparse.Namespace) -> int:
    items = [item for item in CATALOG if not args.category or item.category == args.category]
    rows = [
        [item.key, category_label(item.category), item.name, item.query, money(item.target_price) if item.target_price else "—"]
        for item in items
    ]
    print(_table(["chave", "categoria", "produto", "busca", "alvo"], rows, widths=[30, 12, 38, 30, 12]))
    print(f"\n{len(items)} produto(s) no catálogo.")
    return 0


def cmd_discover(args: argparse.Namespace) -> int:
    init_db()
    with SessionLocal() as session:
        count = sync_catalog(session)
        session.commit()
    print(f"Catálogo sincronizado: {count} buscas.")
    if args.no_collect:
        return 0
    report = collect(
        limit=args.limit,
        category=args.category,
        deep_check=not args.no_deep_check,
        send=not args.no_send,
        progress=print,
    )
    print(report.summary())
    for error in report.errors[:15]:
        print(f"  aviso: {error}")
    return 0


def cmd_add(args: argparse.Namespace) -> int:
    init_db()
    with SessionLocal() as session:
        product = add_custom_product(
            session,
            args.query,
            category=args.category or "other",
            name=args.name,
            target_price=args.target,
            cep=args.cep,
        )
        session.commit()
        print(f"Produto #{product.id} adicionado: {product.name}")
        if not args.no_collect:
            report = collect(query=args.query, limit=1, deep_check=True, send=not args.no_send, progress=print)
            print(report.summary())
            for error in report.errors[:10]:
                print(f"  aviso: {error}")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    init_db()
    with SessionLocal() as session:
        products = list_products(session)
        rows = []
        for product in products:
            watches = session.scalars(
                select(WatchItem).where(WatchItem.product_id == product.id)
            ).all()
            last = max((w.last_collected_at for w in watches if w.last_collected_at), default=None)
            rows.append(
                [
                    product.id,
                    product.catalog_key or "custom",
                    category_label(product.category),
                    product.name,
                    ", ".join(w.query for w in watches)[:46],
                    last.strftime("%d/%m %H:%M") if last else "nunca",
                    money(product.target_price) if product.target_price else "—",
                ]
            )
    print(_table(
        ["id", "chave", "categoria", "produto", "busca", "última coleta", "alvo"],
        rows,
        widths=[5, 26, 11, 36, 46, 15, 11],
    ))
    print(f"\n{len(rows)} produto(s) ativo(s).")
    return 0


def cmd_collect(args: argparse.Namespace) -> int:
    init_db()
    with SessionLocal() as session:
        if not session.scalars(select(Product).limit(1)).first():
            sync_catalog(session)
            session.commit()
            print("Catálogo criado automaticamente.")
    stores = args.store or None
    report = collect(
        limit=args.limit,
        category=args.category,
        query=args.query,
        stores=stores,
        deep_check=not args.no_deep_check,
        send=not args.no_send,
        progress=print,
    )
    print(report.summary())
    for error in report.errors[:20]:
        print(f"  aviso: {error}")
    return 0


def cmd_check_alerts(args: argparse.Namespace) -> int:
    init_db()
    with SessionLocal() as session:
        result = recheck_alerts(session)
        session.commit()
        sent = {"sent": 0, "failed": 0, "reason": ""}
        if not args.no_send:
            sent = dispatch_pending(session)
            session.commit()
    print(f"Alertas criados: {result['created']}")
    print(f"Enviados: {sent.get('sent', 0)} · falhas: {sent.get('failed', 0)}")
    if sent.get("reason"):
        print(f"Telegram: {sent['reason']}")
    return 0


def cmd_alerts(args: argparse.Namespace) -> int:
    init_db()
    with SessionLocal() as session:
        alerts = session.scalars(
            select(Alert).order_by(Alert.created_at.desc()).limit(args.limit)
        ).all()
        rows = [
            [
                alert.id,
                alert.created_at.strftime("%d/%m %H:%M"),
                alert.status,
                f"{alert.risk_score}/100",
                verdict_label(alert.verdict),
                alert.rule,
                alert.title,
                alert.error or "",
            ]
            for alert in alerts
        ]
    print(_table(
        ["id", "quando", "status", "risco", "veredito", "regra", "produto/loja", "erro"],
        rows,
        widths=[5, 12, 8, 8, 14, 15, 48, 30],
    ))
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    checks = run_doctor(live=not args.offline)
    print_doctor(checks)
    failed = [check for check in checks if not check.ok]
    if failed:
        print(f"\n{len(failed)} verificação(ões) com problema.")
    return 0 if not failed else 1


def cmd_telegram_discover(args: argparse.Namespace) -> int:
    init_db()
    chats = discover_chat_ids()
    if not chats:
        print("Nenhuma conversa encontrada.")
        print("Abra o Telegram, procure o bot e envie /start. Depois rode de novo:")
        print("  revenda telegram-discover --save")
        client = TelegramClient()
        me = client.get_me()
        if me.ok and isinstance(me.data, dict):
            print(f"Bot: @{me.data.get('username')}")
        return 1
    print(_table(["chat_id", "tipo", "nome"], [[c["id"], c["type"], c["name"]] for c in chats]))
    target = None
    if args.chat_id:
        wanted = str(args.chat_id).strip()
        target = next((chat for chat in chats if chat["id"] == wanted), None)
        if target is None:
            print(f"chat_id {wanted} não apareceu nas atualizações do bot.")
            print("Adicione o bot ao grupo e mande /start@revendabotbotbot nele.")
            return 1
    elif args.save:
        target = chats[0]
    if target:
        with SessionLocal() as session:
            save_setting(session, "telegram_chat_id", target["id"])
            session.commit()
        print(f"chat_id salvo: {target['id']} ({target['type']} · {target['name']})")
    else:
        print(
            "Para salvar: revenda telegram-discover --save "
            "(primeiro) ou --save --chat-id <id>"
        )
    return 0


def cmd_telegram_test(args: argparse.Namespace) -> int:
    init_db()
    client = TelegramClient()
    if not client.token:
        print("Token ausente. Defina REVENDA_TELEGRAM_BOT_TOKEN no .env")
        return 1
    with SessionLocal() as session:
        if not client.chat_id:
            client.chat_id = get_setting(session, "telegram_chat_id", "")
    me = client.get_me()
    if not me.ok:
        print(f"Token inválido: {me.error}")
        return 1
    username = me.data.get("username") if isinstance(me.data, dict) else "?"
    if not client.chat_id:
        print(f"Bot @{username} válido, mas chat_id ausente.")
        print("Envie /start para o bot e rode: revenda telegram-discover --save")
        return 1
    ok, error = client.send_message(
        "<b>Revenda Radar conectado!</b>\n"
        f"Bot: @{username}\n"
        f"Token: {mask_token(client.token)}\n"
        "Os alertas de preço chegarão neste chat."
    )
    if ok:
        print(f"Mensagem enviada para o chat {client.chat_id}.")
        return 0
    print(f"Falha ao enviar: {error}")
    return 1


def cmd_target(args: argparse.Namespace) -> int:
    init_db()
    with SessionLocal() as session:
        product = set_target(session, args.product, args.price)
        session.commit()
        if product is None:
            print(f"Produto não encontrado: {args.product}")
            return 1
        if args.price is None:
            print(f"Preço-alvo removido de {product.name}.")
        else:
            print(f"Preço-alvo de {product.name}: {money(product.target_price)}")
    return 0


def cmd_search(args: argparse.Namespace) -> int:
    results = search_all(args.query, limit=args.limit, stores=args.store or None)
    rows = []
    for row in results:
        if row.get("error"):
            rows.append([row["store_label"], "ERRO", row["error"], "", ""])
        else:
            rows.append(
                [
                    row["store_label"],
                    money(row["price"]),
                    condition_label(row["condition"]),
                    (row.get("seller") or "—")[:24],
                    row["title"][:60],
                ]
            )
    print(_table(["loja", "preço", "condição", "vendedor", "título"], rows, widths=[14, 13, 12, 24, 62]))
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    from .scheduler import run_forever

    try:
        run_forever(
            interval_minutes=args.interval,
            batch_size=args.batch,
            category=args.category,
        )
    except KeyboardInterrupt:
        print("Encerrado.")
    return 0


def cmd_dashboard(args: argparse.Namespace) -> int:
    app_path = Path(__file__).resolve().parent.parent / "dashboard" / "app.py"
    cmd = [
        sys.executable,
        "-m",
        "streamlit",
        "run",
        str(app_path),
        "--server.port",
        str(args.port),
        "--server.headless",
        "true" if args.headless else "false",
    ]
    print("Abrindo dashboard...")
    return subprocess.call(cmd)


def cmd_latest(args: argparse.Namespace) -> int:
    init_db()
    with SessionLocal() as session:
        offers = latest_offers(session, limit=args.limit)
    rows = [
        [
            offer["product"][:28],
            store_label(offer["store"]),
            condition_label(offer["condition"]),
            money(offer["total"]),
            offer["risk_score"] if offer["risk_score"] is not None else "—",
            verdict_label(offer["verdict"]),
            offer["title"][:42],
        ]
        for offer in offers
    ]
    print(_table(
        ["produto", "loja", "cond.", "total", "risco", "veredito", "anúncio"],
        rows,
        widths=[28, 13, 9, 12, 6, 12, 44],
    ))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="revenda",
        description="Revenda Radar — monitor de preços com investigação do motivo do desconto.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init", help="cria o banco e sincroniza o catálogo")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("catalog", help="lista o catálogo curado")
    p.add_argument("--category", choices=CATEGORIES)
    p.set_defaults(func=cmd_catalog)

    p = sub.add_parser("discover", help="sincroniza o catálogo e já coleta")
    p.add_argument("--category", choices=CATEGORIES)
    p.add_argument("--limit", type=int)
    p.add_argument("--no-collect", action="store_true")
    p.add_argument("--no-deep-check", action="store_true")
    p.add_argument("--no-send", action="store_true")
    p.set_defaults(func=cmd_discover)

    p = sub.add_parser("add", help="adiciona uma busca personalizada")
    p.add_argument("--query", required=True)
    p.add_argument("--category", choices=CATEGORIES + ("other",), default="other")
    p.add_argument("--name")
    p.add_argument("--target", type=float)
    p.add_argument("--cep")
    p.add_argument("--no-collect", action="store_true")
    p.add_argument("--no-send", action="store_true")
    p.set_defaults(func=cmd_add)

    p = sub.add_parser("list", help="lista produtos monitorados")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("latest", help="mostra as últimas ofertas coletadas")
    p.add_argument("--limit", type=int, default=40)
    p.set_defaults(func=cmd_latest)

    p = sub.add_parser("collect", help="coleta preços agora")
    p.add_argument("--limit", type=int)
    p.add_argument("--category", choices=CATEGORIES)
    p.add_argument("--query")
    p.add_argument("--store", action="append", help="repetir para limitar lojas (kabum, carrefour, ...)")
    p.add_argument("--no-deep-check", action="store_true")
    p.add_argument("--no-send", action="store_true")
    p.set_defaults(func=cmd_collect)

    p = sub.add_parser("check-alerts", help="reavalia últimos preços e envia pendentes")
    p.add_argument("--no-send", action="store_true")
    p.set_defaults(func=cmd_check_alerts)

    p = sub.add_parser("alerts", help="lista alertas recentes")
    p.add_argument("--limit", type=int, default=30)
    p.set_defaults(func=cmd_alerts)

    p = sub.add_parser("target", help="define/remove preço-alvo de um produto")
    p.add_argument("--product", required=True, help="catalog_key ou id")
    p.add_argument("--price", type=float)
    p.set_defaults(func=cmd_target)

    p = sub.add_parser("search", help="busca ao vivo, sem gravar")
    p.add_argument("--query", required=True)
    p.add_argument("--limit", type=int, default=8)
    p.add_argument("--store", action="append")
    p.set_defaults(func=cmd_search)

    p = sub.add_parser("doctor", help="diagnóstico de banco, lojas e Telegram")
    p.add_argument("--offline", action="store_true")
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("telegram-discover", help="descobre chat_id pelas mensagens do bot")
    p.add_argument("--save", action="store_true")
    p.add_argument("--chat-id", help="salva um chat_id específico (ex.: grupo)")
    p.set_defaults(func=cmd_telegram_discover)

    p = sub.add_parser("telegram-test", help="envia mensagem de teste")
    p.set_defaults(func=cmd_telegram_test)

    p = sub.add_parser("run", help="agendador contínuo")
    p.add_argument("--interval", type=int, default=60, help="minutos entre rodadas")
    p.add_argument("--batch", type=int, help="produtos por rodada")
    p.add_argument("--category", choices=CATEGORIES)
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("dashboard", help="abre o dashboard Streamlit")
    p.add_argument("--port", type=int, default=8501)
    p.add_argument("--headless", action="store_true")
    p.set_defaults(func=cmd_dashboard)

    return parser


def main(argv: list[str] | None = None) -> int:
    _utf8()
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args) or 0)


if __name__ == "__main__":
    raise SystemExit(main())
