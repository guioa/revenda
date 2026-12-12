# -*- coding: utf-8 -*-
"""Regressões encontradas na revisão independente (condição, disponibilidade,
matching e segurança)."""
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

from app.alerts import dispatch_pending, save_alert
from app.catalog import add_custom_product
from app.collection import resolve_condition
from app.collectors.base import Offer
from app.collectors.buscape import offers_from_mosaico_html
from app.investigation import _is_allowed_fetch_url, investigate
from app.market import best_new_snapshot, market_stats
from app.matching import find_damage, match_offer
from app.models import Alert, Listing, PriceSnapshot, Product, utcnow


def _offer(title: str, *, condition="new", store="kabum") -> Offer:
    return Offer(
        store=store,
        title=title,
        url="https://example.com/p/1",
        price=Decimal("3000"),
        store_sku="1",
        condition=condition,
    )


def _product(session, *, name="Apple iPhone 13 128GB", model="iphone 13", storage=128):
    product = Product(
        name=name,
        normalized=name.lower(),
        model_key=model,
        category="iphone",
        storage_gb=storage,
        is_active=True,
    )
    session.add(product)
    session.commit()
    return product


def _listing(
    session,
    product,
    *,
    condition="new",
    available=True,
    store="kabum",
    sku="1",
    image_url=None,
):
    listing = Listing(
        product_id=product.id,
        store=store,
        store_sku=sku,
        title="Apple iPhone 13 128GB",
        url="https://example.com/p/1",
        image_url=image_url,
        seller="Loja",
        condition=condition,
        available=available,
    )
    session.add(listing)
    session.commit()
    return listing


def _snapshot(session, product, listing, total=800, *, available=True, when=None):
    snapshot = PriceSnapshot(
        listing_id=listing.id,
        product_id=product.id,
        price=total,
        total=total,
        available=available,
        captured_at=when or utcnow(),
    )
    session.add(snapshot)
    session.commit()
    return snapshot


# --- matching -------------------------------------------------------------

def test_multi_capacity_is_rejected_for_higher_capacity(galaxy_s24):
    # Título lista 128/256/512; o preço é o da menor capacidade, então não pode
    # ser comparado com o produto de 256GB.
    result = match_offer(
        galaxy_s24, _offer("Samsung Galaxy S24 128GB/256GB/512GB")
    )
    assert result.accepted is False
    assert "capacidades" in " ".join(result.reasons)


def test_glued_model_title_is_accepted(iphone13):
    assert match_offer(iphone13, _offer("iPhone13 128GB")).accepted is True


def test_anc_is_not_an_edition(session):
    product = _product(
        session,
        name="Sony WH-1000XM5",
        model="sony wh 1000xm5",
        storage=None,
    )
    product.category = "headphone"
    session.commit()
    assert match_offer(
        product, _offer("Sony WH-1000XM5 ANC Bluetooth", store="buscape")
    ).accepted is True


def test_spaced_storage_model_key_is_not_degenerate(session):
    product = add_custom_product(session, "iphone 13 128 gb")
    session.commit()
    assert product.model_key == "iphone 13"
    assert match_offer(product, _offer("Apple iPhone 13 128GB")).accepted is True
    assert match_offer(product, _offer("Apple iPhone 14 128GB")).accepted is False


def test_sem_defeito_is_not_damage():
    assert find_damage("iPhone 13 128GB sem defeito") == []
    assert find_damage("iPhone 13 128GB com defeito") == ["defeito"]


# --- condição -------------------------------------------------------------

def test_resolve_condition_keeps_aggregator_unknown():
    assert resolve_condition(_offer("iPhone 13 128GB", condition="unknown", store="buscape")) == "unknown"
    assert resolve_condition(_offer("iPhone 13 128GB", condition="unknown", store="kabum")) == "new"
    assert resolve_condition(_offer("iPhone 13 128GB Usado", condition="unknown", store="kabum")) == "used"


def test_buscape_declared_condition_wins_over_title():
    html = (
        '<html><body><script id="__NEXT_DATA__" type="application/json">'
        '{"props":{"initialReduxState":{"hits":{"hits":[{"name":"iPhone 13 128GB",'
        '"price":3299,"url":"/p","objectId":"1","condition":"used",'
        '"bestOffer":{"merchantName":"Loja"}}]}}}}'
        "</script></body></html>"
    )
    offers = offers_from_mosaico_html(
        html, source="buscape", base_url="https://www.buscape.com.br"
    )
    assert offers[0].condition == "used"


# --- disponibilidade ------------------------------------------------------

def test_market_does_not_fall_back_to_old_available_snapshot(session):
    product = _product(session)
    listing = _listing(session, product, sku="a")
    base = utcnow() - timedelta(days=2)
    _snapshot(session, product, listing, 1000, available=True, when=base)
    # Último snapshot do anúncio está esgotado; o preço antigo não vale.
    listing.available = False
    session.commit()
    _snapshot(session, product, listing, 1500, available=False, when=base + timedelta(days=1))
    other = _listing(session, product, store="carrefour", sku="b")
    _snapshot(session, product, other, 1200, available=True, when=base)

    stats = market_stats(session, product.id, condition="new")
    assert stats.count == 1
    assert stats.minimum == 1200


def test_best_new_ignores_unavailable_latest_snapshot(session):
    product = _product(session)
    listing = _listing(session, product, sku="a")
    base = utcnow() - timedelta(days=2)
    _snapshot(session, product, listing, 1000, available=True, when=base)
    listing.available = False
    session.commit()
    _snapshot(session, product, listing, 1500, available=False, when=base + timedelta(days=1))
    assert best_new_snapshot(session, product.id) is None


# --- alertas --------------------------------------------------------------

def _investigation(verdict="legit", score=12):
    return SimpleNamespace(verdict=verdict, score=score, signals=[], headline="ok", reasons=[])


def _stats():
    from app.market import MarketStats

    return MarketStats(product_id=1, median=1000, minimum=700, maximum=1200, count=5, stores=3)


def _decision():
    return SimpleNamespace(rule="below_market", reference=1000.0, discount=0.2, label="abaixo")


def test_save_alert_refuses_used_listing(session):
    product = _product(session)
    listing = _listing(session, product, condition="used")
    snapshot = _snapshot(session, product, listing)
    assert (
        save_alert(
            session,
            product=product,
            listing=listing,
            snapshot=snapshot,
            stats=_stats(),
            decision=_decision(),
            investigation=_investigation(),
        )
        is None
    )


def test_blocked_alert_does_not_block_later_legit_alert(session):
    product = _product(session)
    listing = _listing(session, product)
    snapshot = _snapshot(session, product, listing)
    session.add(
        Alert(
            product_id=product.id,
            snapshot_id=snapshot.id,
            rule="below_market",
            title="suspeita",
            message="x",
            risk_score=60,
            verdict="avoid",
            status="blocked",
        )
    )
    session.commit()

    alert = save_alert(
        session,
        product=product,
        listing=listing,
        snapshot=snapshot,
        stats=_stats(),
        decision=_decision(),
        investigation=_investigation(),
    )
    assert alert is not None
    assert alert.status == "pending"


def test_same_price_does_not_realert_but_lower_price_does(session):
    product = _product(session)
    listing = _listing(session, product)
    first = _snapshot(session, product, listing, total=800)
    session.add(
        Alert(
            product_id=product.id,
            snapshot_id=first.id,
            rule="below_market",
            title="alerta",
            message="x",
            status="sent",
            created_at=utcnow() - timedelta(hours=20),
        )
    )
    session.commit()

    same = _snapshot(session, product, listing, total=800)
    assert (
        save_alert(
            session,
            product=product,
            listing=listing,
            snapshot=same,
            stats=_stats(),
            decision=_decision(),
            investigation=_investigation(),
        )
        is None
    )

    lower = _snapshot(session, product, listing, total=700)
    alert = save_alert(
        session,
        product=product,
        listing=listing,
        snapshot=lower,
        stats=_stats(),
        decision=_decision(),
        investigation=_investigation(),
    )
    assert alert is not None


def test_repeated_blocked_alert_is_idempotent(session):
    product = _product(session)
    listing = _listing(session, product)
    snapshot = _snapshot(session, product, listing)

    first = save_alert(
        session,
        product=product,
        listing=listing,
        snapshot=snapshot,
        stats=_stats(),
        decision=_decision(),
        investigation=_investigation(verdict="avoid", score=60),
    )
    assert first is not None
    assert first.status == "blocked"
    assert (
        save_alert(
            session,
            product=product,
            listing=listing,
            snapshot=snapshot,
            stats=_stats(),
            decision=_decision(),
            investigation=_investigation(verdict="avoid", score=60),
        )
        is None
    )
    assert session.query(Alert).count() == 1


def test_blocked_duplicate_listing_is_not_repeated(session):
    product = _product(session)
    first_listing = _listing(session, product, sku="a")
    first_snapshot = _snapshot(session, product, first_listing, total=1969)
    second_listing = _listing(session, product, sku="b")
    second_snapshot = _snapshot(session, product, second_listing, total=1969)

    assert (
        save_alert(
            session,
            product=product,
            listing=first_listing,
            snapshot=first_snapshot,
            stats=_stats(),
            decision=_decision(),
            investigation=_investigation(verdict="avoid", score=60),
        )
        is not None
    )
    assert (
        save_alert(
            session,
            product=product,
            listing=second_listing,
            snapshot=second_snapshot,
            stats=_stats(),
            decision=_decision(),
            investigation=_investigation(verdict="avoid", score=60),
        )
        is None
    )
    assert session.query(Alert).count() == 1


def test_blocked_snapshot_can_become_pending(session):
    product = _product(session)
    listing = _listing(session, product)
    snapshot = _snapshot(session, product, listing)

    blocked = save_alert(
        session,
        product=product,
        listing=listing,
        snapshot=snapshot,
        stats=_stats(),
        decision=_decision(),
        investigation=_investigation(verdict="avoid", score=60),
    )
    alert = save_alert(
        session,
        product=product,
        listing=listing,
        snapshot=snapshot,
        stats=_stats(),
        decision=_decision(),
        investigation=_investigation(),
    )
    assert alert is not None
    assert alert.id == blocked.id
    assert alert.status == "pending"
    assert session.query(Alert).count() == 1


def test_photo_caption_is_safe_and_short():
    from app.telegram import photo_caption

    short = "linha curta"
    assert photo_caption(short) == short
    long = "\n".join(f"linha {i}" for i in range(400))
    caption = photo_caption(long)
    assert caption is not None
    assert len(caption) <= 1000
    assert caption.endswith("…")


class _PhotoClient:
    token = "x"
    chat_id = "1"

    def __init__(self, photo_ok=True):
        self.photo_ok = photo_ok
        self.photos = []
        self.messages = []

    def send_photo(self, photo, caption="", chat_id=None):
        self.photos.append((photo, caption))
        return self.photo_ok, "" if self.photo_ok else "imagem quebrada"

    def send_message(self, text, chat_id=None):
        self.messages.append(text)
        return True, ""


def _pending_alert(session, product, listing, snapshot):
    alert = Alert(
        product_id=product.id,
        snapshot_id=snapshot.id,
        rule="below_market",
        title="alerta",
        message="<b>iPhone 13 128GB</b>\n<b>R$ 800,00</b>\n<a href='https://example.com'>Abrir</a>",
        status="pending",
    )
    session.add(alert)
    session.commit()
    return alert


def test_dispatch_sends_photo_with_caption(session):
    product = _product(session)
    listing = _listing(
        session, product, image_url="https://cdn.example.com/iphone.jpg"
    )
    snapshot = _snapshot(session, product, listing)
    _pending_alert(session, product, listing, snapshot)

    client = _PhotoClient(photo_ok=True)
    result = dispatch_pending(session, client=client)
    assert result["sent"] == 1
    assert client.photos and client.photos[0][0].endswith("iphone.jpg")
    assert client.photos[0][1].startswith("<b>iPhone 13 128GB</b>")
    assert client.messages == []


def test_dispatch_falls_back_to_text_when_photo_fails(session):
    product = _product(session)
    listing = _listing(
        session, product, image_url="https://cdn.example.com/broken.jpg"
    )
    snapshot = _snapshot(session, product, listing)
    _pending_alert(session, product, listing, snapshot)

    client = _PhotoClient(photo_ok=False)
    result = dispatch_pending(session, client=client)
    assert result["sent"] == 1
    assert client.photos
    assert len(client.messages) == 1


def test_dispatch_skips_used_or_expired_alerts(session):
    product = _product(session)
    used_listing = _listing(session, product, condition="used", sku="used")
    used_snapshot = _snapshot(session, product, used_listing)
    session.add(
        Alert(
            product_id=product.id,
            snapshot_id=used_snapshot.id,
            rule="below_market",
            title="usado",
            message="x",
            status="pending",
        )
    )
    new_listing = _listing(session, product, sku="old")
    old_snapshot = _snapshot(session, product, new_listing, when=utcnow() - timedelta(days=3))
    session.add(
        Alert(
            product_id=product.id,
            snapshot_id=old_snapshot.id,
            rule="below_market",
            title="antigo",
            message="y",
            status="pending",
            created_at=utcnow() - timedelta(days=3),
        )
    )
    session.commit()

    class FakeClient:
        token = "x"
        chat_id = "1"

        def __init__(self):
            self.sent = []

        def send_message(self, text, chat_id=None):
            self.sent.append(text)
            return True, ""

    client = FakeClient()
    result = dispatch_pending(session, client=client)
    assert result["sent"] == 0
    assert result["skipped"] == 2
    assert client.sent == []
    statuses = {alert.status for alert in session.query(Alert).all()}
    assert statuses == {"failed"}


# --- investigação / segurança --------------------------------------------

def test_damage_title_forces_avoid_even_with_clearance(session):
    product = _product(session)
    listing = _listing(session, product)
    listing.title = "iPhone 13 128GB tela trincada liquidação"
    session.commit()
    snapshot = _snapshot(session, product, listing, total=500)
    result = investigate(
        product=product,
        listing=listing,
        snapshot=snapshot,
        stats=SimpleNamespace(median=1000, count=5, stores=3, minimum=700, maximum=1200),
        page_text=None,
    )
    assert result.verdict == "avoid"


def test_fetch_page_text_only_allows_store_domains():
    assert _is_allowed_fetch_url("https://www.kabum.com.br/produto/1") is True
    assert _is_allowed_fetch_url("https://pt.aliexpress.com/item/1.html") is True
    assert _is_allowed_fetch_url("http://www.kabum.com.br/produto/1") is False
    assert _is_allowed_fetch_url("https://127.0.0.1/") is False
    assert _is_allowed_fetch_url("https://169.254.169.254/latest/meta-data") is False
    assert _is_allowed_fetch_url("https://evil.example.com/") is False
