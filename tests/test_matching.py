# -*- coding: utf-8 -*-
from decimal import Decimal

from app.collectors.base import Offer
from app.matching import (
    canonical_gtin,
    detect_condition,
    editions,
    match_offer,
    storage_values,
)


def offer(title: str, *, ean=None, condition="new", price=Decimal("3000")) -> Offer:
    return Offer(
        store="kabum",
        title=title,
        url="https://example.com/p/1",
        price=price,
        store_sku="1",
        ean=ean,
        condition=condition,
    )


def test_matches_same_iphone(iphone13):
    result = match_offer(iphone13, offer("Apple iPhone 13 128GB Meia-noite"))
    assert result.accepted is True
    assert result.score > 0.9


def test_rejects_pro_variant(iphone13):
    result = match_offer(iphone13, offer("Apple iPhone 13 Pro 128GB"))
    assert result.accepted is False
    assert "edição" in " ".join(result.reasons)


def test_rejects_different_generation(iphone13):
    result = match_offer(iphone13, offer("Apple iPhone 14 128GB"))
    assert result.accepted is False
    assert "modelo" in " ".join(result.reasons)


def test_rejects_different_storage(iphone13):
    result = match_offer(iphone13, offer("Apple iPhone 13 256GB"))
    assert result.accepted is False
    assert "armazenamento" in " ".join(result.reasons)


def test_accepts_multi_storage_title(iphone13):
    result = match_offer(
        iphone13,
        offer("iPhone 13 Original Desbloqueado 128GB/256GB/512GB"),
    )
    assert result.accepted is True


def test_rejects_watch_size(watch9):
    result = match_offer(watch9, offer("Apple Watch Series 9 45mm GPS"))
    assert result.accepted is False
    assert "tamanho" in " ".join(result.reasons)


def test_rejects_accessory(iphone13):
    result = match_offer(iphone13, offer("Capa Case para iPhone 13 128GB"))
    assert result.accepted is False


def test_rejects_parts(iphone13):
    result = match_offer(iphone13, offer("iPhone 13 128GB para retirada de peças"))
    assert result.accepted is False


def test_rejects_pen_drive_and_slot(iphone13):
    assert match_offer(
        iphone13, offer("Pen Drive SanDisk USB-C para iPhone 13 128GB")
    ).accepted is False
    assert match_offer(
        iphone13, offer("WYLIE para iPhone 13 com Slot Integrado Dual Card")
    ).accepted is False


def test_rejects_titles_starting_with_part_or_case(galaxy_s24):
    assert match_offer(
        galaxy_s24,
        offer("Display LCD e tela sensível ao toque Galaxy S24 256GB"),
    ).accepted is False
    assert match_offer(
        galaxy_s24,
        offer("Estojo Rígido EVA Galaxy S24 256GB"),
    ).accepted is False
    assert match_offer(
        galaxy_s24,
        offer("Adequado para Galaxy S24 256GB com carregamento sem fio"),
    ).accepted is False


def test_rejects_motherboard_and_oem_display(iphone13, galaxy_s24):
    assert match_offer(
        iphone13,
        offer("Placa-mãe desbloqueada para iPhone 13 128GB com Face ID"),
    ).accepted is False
    assert match_offer(
        galaxy_s24,
        offer("OEM 120Hz AMOLED Para Samsung Galaxy S24 Display Substituição Da Tela"),
    ).accepted is False


def test_rejects_accessory_phrase(iphone13):
    result = match_offer(iphone13, offer("Película de vidro para iPhone 13 128GB"))
    assert result.accepted is False


def test_rejects_absurd_price_floor(iphone13):
    result = match_offer(iphone13, offer("iPhone 13 128GB", price=500))
    assert result.accepted is False
    assert "piso" in " ".join(result.reasons)


def test_rejects_iphone_16e_for_iphone_16(iphone16):
    for title in (
        "Apple iPhone 16e 128GB",
        "Apple iPhone16e 128GB",
        "iPhone 16 E 128GB",
        # Título real da KaBuM: código de peça + eSIM depois do "16e".
        "Apple Iphone 16e A3212 Esim 128GB 8GB Ram 6.1 - Black",
    ):
        assert match_offer(iphone16, offer(title)).accepted is False


def test_accepts_plain_iphone_16(iphone16):
    assert match_offer(iphone16, offer("Apple iPhone 16 128GB")).accepted is True


def test_rejects_plus_and_ultra_editions(galaxy_s24):
    assert match_offer(galaxy_s24, offer("Samsung Galaxy S24+ 256GB")).accepted is False
    assert match_offer(galaxy_s24, offer("Samsung Galaxy S24 Plus 256GB")).accepted is False
    assert match_offer(galaxy_s24, offer("Samsung Galaxy S24 Ultra 256GB")).accepted is False
    assert match_offer(galaxy_s24, offer("Samsung Galaxy S24 256GB")).accepted is True


def test_plus_outside_model_is_not_an_edition(galaxy_s24):
    assert match_offer(
        galaxy_s24,
        offer("Samsung Galaxy S24 5G 256GB Camera 50MP + 12MP Selfie"),
    ).accepted is True


def test_plus_in_camera_specs_is_not_an_edition(iphone16):
    assert match_offer(
        iphone16,
        offer("Apple iPhone 16 128GB 48+12MP Nano + eSIM"),
    ).accepted is True


def test_used_is_accepted_but_condition_detected(iphone13):
    result = match_offer(iphone13, offer("iPhone 13 128GB Usado - Excelente", condition="used"))
    assert result.accepted is True
    assert detect_condition("iPhone 13 128GB Usado - Excelente") == "used"


def test_detect_conditions():
    assert detect_condition("iPhone 13 Vitrine") == "openbox"
    assert detect_condition("iPhone 13 Recondicionado") == "refurbished"
    assert detect_condition("iPhone 13 Lacrado") == "new"
    assert detect_condition("iPhone 13") == "unknown"


def test_editions_and_storage():
    assert editions("iPhone 15 Pro Max") == {"pro max"}
    assert editions("iPhone 15 Pro") == {"pro"}
    assert storage_values("iPhone 13 128GB") == {128}
    assert storage_values("SSD 1TB") == {1024}
    # RAM não pode ser confundida com armazenamento.
    assert storage_values("Smartphone Moto G84 5G 256GB 8GB RAM") == {256}
    assert storage_values("Moto G84 256GB 8GB de memória RAM") == {256}
    assert storage_values("RAM 8GB 128GB") == {128}
    # "512GB 12GB" (RAM sem a palavra) não é título multi-capacidade.
    assert storage_values("Poco X6 Pro 512GB 12GB") == {512}
    # Multi-capacidade real continua sendo detectada.
    assert storage_values("iPhone 13 128GB/256GB") == {128, 256}
    assert storage_values("iPhone 11 64GB 4GB RAM") == {64}


def test_accepts_phone_title_with_storage_and_ram(session):
    from app.matching import normalize_title
    from app.models import Product

    product = Product(
        catalog_key="moto-g84-256",
        name="Motorola Moto G84 256GB",
        normalized=normalize_title("Motorola Moto G84 256GB"),
        model_key="moto g84",
        category="phone",
        storage_gb=256,
        is_active=True,
    )
    session.add(product)
    session.commit()

    result = match_offer(
        product,
        offer("Smartphone Motorola Moto G84 5G 256GB 8GB RAM Câmera 50MP"),
    )
    assert result.accepted is True, result.reasons

    result = match_offer(
        product,
        offer("Celular Xiaomi Pocophone Poco X6 Pro 512GB 12 GB RAM"),
    )
    # Modelo diferente: o ponto aqui é não rejeitar por "várias capacidades".
    assert "várias capacidades" not in " ".join(result.reasons)


def test_gtin_validation():
    assert canonical_gtin("7891234567895") is None or len(canonical_gtin("7891234567895")) == 14
    # EAN-13 válido conhecido: 4006381333931
    assert canonical_gtin("4006381333931") == "04006381333931"
    assert canonical_gtin("123") is None
