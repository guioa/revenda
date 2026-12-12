# -*- coding: utf-8 -*-
import json

import pytest

from app.collectors.aliexpress import (
    extract_json_object,
    item_list_from_html,
    offers_from_aliexpress_html,
)
from app.collectors.base import StoreBlocked
from app.collectors.buscape import offers_from_mosaico_html
from app.collectors.carrefour import offers_from_carrefour_json
from app.collectors.kabum import offers_from_kabum_html


def _next_data(payload: dict) -> str:
    return (
        "<html><body>"
        f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(payload)}</script>'
        "</body></html>"
    )


def test_kabum_parser():
    item = {
        "code": 123,
        "name": "Apple iPhone 13 128GB",
        "friendlyName": "iphone-13-128gb",
        "price": 3999,
        "priceWithDiscount": 3499,
        "oldPrice": 3999,
        "available": True,
        "thumbnail": "https://img/1.jpg",
        "sellerName": "KaBuM!",
        "averageRating": 4.8,
        "ratingCount": 100,
        "description": "<p>Produto novo e lacrado</p>",
    }
    data = json.dumps({"catalogServer": {"data": [item]}})
    html = _next_data({"props": {"pageProps": {"data": data}}})
    offers = offers_from_kabum_html(html)
    assert len(offers) == 1
    offer = offers[0]
    assert offer.store == "kabum"
    assert float(offer.price) == 3499
    assert float(offer.list_price) == 3999
    assert offer.condition == "new"
    assert offer.url.endswith("/produto/123/iphone-13-128gb")


def test_kabum_used_condition():
    item = {
        "code": 9,
        "name": "Usado - iPhone 13 Pro 256GB",
        "friendlyName": "usado",
        "priceWithDiscount": 2000,
        "available": True,
        "description": "Produto usado com garantia",
    }
    data = json.dumps({"catalogServer": {"data": [item]}})
    offers = offers_from_kabum_html(_next_data({"props": {"pageProps": {"data": data}}}))
    assert offers[0].condition == "used"


def test_carrefour_parser_picks_available_seller():
    payload = {
        "products": [
            {
                "productName": "Iphone 13 Apple 128gb Estelar - Vitrine",
                "link": "/iphone-13/p",
                "description": "Aparelho seminovo de vitrine",
                "items": [
                    {
                        "itemId": "1",
                        "nameComplete": "Iphone 13 Apple 128gb Estelar - Vitrine",
                        "ean": "7890000000314",
                        "images": [{"imageUrl": "https://img/carrefour.jpg"}],
                        "sellers": [
                            {
                                "sellerName": "Carrefour",
                                "commertialOffer": {"Price": 0, "AvailableQuantity": 0},
                            },
                            {
                                "sellerName": "BCMAGAZINE",
                                "commertialOffer": {
                                    "Price": 2299,
                                    "ListPrice": 2499,
                                    "AvailableQuantity": 5,
                                },
                            },
                        ],
                    }
                ],
            }
        ]
    }
    offers = offers_from_carrefour_json(payload)
    assert len(offers) == 1
    offer = offers[0]
    assert offer.store == "carrefour"
    assert float(offer.price) == 2299
    assert offer.seller == "BCMAGAZINE"
    assert offer.condition == "openbox"
    assert offer.url.startswith("https://www.carrefour.com.br/")


def test_aliexpress_parser():
    content = [
        {
            "productId": "1005006603960063",
            "title": {"displayTitle": "iPhone 13 128GB Original"},
            "image": {"imgUrl": "//ae-pic-a1.aliexpress-media.com/x.jpg"},
            "prices": {
                "salePrice": {"minPrice": 2036.99, "formattedPrice": "R$ 2.036,99"},
            },
            "sellingPoints": [
                {"source": "Free_Shipping_atm", "materials": [{"value": "<span>Frete grátis</span>"}]}
            ],
            "evaluation": {"starRating": 4.2},
            "trade": {"realTradeCount": "241"},
        }
    ]
    html = "<script>window.x = " + json.dumps({"itemList": {"content": content}}) + ";</script>"
    offers = offers_from_aliexpress_html(html)
    assert len(offers) == 1
    offer = offers[0]
    assert float(offer.price) == 2036.99
    assert offer.image_url.startswith("https://")
    assert offer.shipping == 0
    assert offer.extra["sales"] == 241
    assert "item/1005006603960063.html" in offer.url


def test_aliexpress_punish_page_is_temporary_block():
    html = '<script>location.href="/_____tmd_____/punish?x5secdata=abc"</script>'
    with pytest.raises(StoreBlocked, match="anti-bot"):
        item_list_from_html(html)


def test_extract_json_object_handles_strings():
    text = 'prefix {"a": {"b": "}"}, "c": [1,2]} suffix'
    start = text.index("{")
    assert json.loads(extract_json_object(text, start))["a"]["b"] == "}"


def test_buscape_parser():
    hit = {
        "name": "iPhone 13 128GB 4GB",
        "price": 3299,
        "url": "/celular/smartphone-apple-iphone-13-128gb-ios",
        "image": "https://img/buscape.jpg",
        "objectId": "product12474754",
        "bestOffer": {"merchantName": "Amazon"},
        "merchants": [{"name": "Amazon"}],
        "storeCount": 1,
        "condition": "new",
        "categoryName": "Celular e Smartphone",
    }
    payload = {"props": {"initialReduxState": {"hits": {"hits": [hit, {"name": "Sem preço"}]}}}}
    offers = offers_from_mosaico_html(
        _next_data(payload), source="buscape", base_url="https://www.buscape.com.br"
    )
    assert len(offers) == 1
    offer = offers[0]
    assert float(offer.price) == 3299
    assert offer.seller == "Amazon"
    assert offer.store == "buscape"
    assert offer.url == "https://www.buscape.com.br/celular/smartphone-apple-iphone-13-128gb-ios"
    assert offer.extra["aggregator"] == "buscape"
