# -*- coding: utf-8 -*-
"""Normalização, matching de produto e conflitos de modelo/medida.

O matching é a parte que evita alertas falsos. Ele combina:
- EAN/GTIN (quando as duas pontas têm);
- ``model_key`` do produto (ex.: ``iphone 13``) presente no título;
- edição (Pro, Pro Max, Ultra, Plus, FE, Classic, SE...);
- armazenamento (128GB ≠ 256GB);
- rejeição de acessórios e anúncios de peças.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from .collectors.base import Offer
from .models import Product

ACCENT_MAP = str.maketrans(
    "áàâãäéèêëíìîïóòôõöúùûüçÁÀÂÃÄÉÈÊËÍÌÎÏÓÒÔÕÖÚÙÛÜÇ",
    "aaaaaeeeeiiiiooooouuuucAAAAAEEEEIIIIOOOOOUUUUC",
)

SYNONYMS = {
    "smartphone": "celular",
    "telefone": "celular",
    "notebook": "laptop",
    "refrigerador": "geladeira",
    "lavadora": "maquina de lavar",
    "tv": "televisao",
}

ACCESSORY_TOKENS = {
    "capa",
    "capas",
    "case",
    "funda",
    "pelicula",
    "peliculas",
    "protetor",
    "protetores",
    "suporte",
    "suportes",
    "carregador",
    "carregadores",
    "cabo",
    "cabos",
    "adaptador",
    "adaptadores",
    "powerbank",
    "power bank",
    "bateria externa",
    "kit",
    "bumper",
    "controle",
    "mousepad",
    "pen drive",
    "pendrive",
    "cartao",
    "cartao de memoria",
    "micro sd",
    "slot",
    "sim card",
    "dual card",
    "tela para",
    "display para",
    "bateria para",
    "tampa",
    "aro",
    "lente",
}

PART_TOKENS = {
    "sucata",
    "para pecas",
    "para retirada de pecas",
    "retirada de pecas",
    "somente peca",
    "somente pecas",
    "apenas pecas",
    "placa",
    "placa mae",
    "conector de carga",
    "flex",
    "carcaca",
    "somente tela",
    "somente display",
    "somente bateria",
    "substituicao",
    "reposicao",
    "reparo",
    "conserto",
    "oem",
}

# Títulos que começam com peça/acessório quase nunca são o aparelho:
# "Display LCD ... Garmin", "Estojo Rígido ... JBL", "Adequado para fones ...".
LEADING_ACCESSORY_RE = re.compile(
    r"^(?:estojo|display|tela|placa|bateria|capa|pelicula|protetor|carregador|"
    r"cabo|adaptador|suporte|kit)\b"
    r"|^(?:adequado|compativel)\s+para\b"
)

# Piso de sanidade: evita casar capinha/pendrive como se fosse o aparelho.
MIN_PRICE_BY_CATEGORY = {
    "iphone": 900.0,
    "phone": 400.0,
    "smartwatch": 150.0,
    "headphone": 40.0,
}

# Edições que mudam o produto. A ordem importa: "pro max" antes de "pro".
EDITION_PHRASES = [
    "pro max",
    "pro",
    "plus",
    "ultra",
    "mini",
    "fe",
    "classic",
    "se",
    "air",
    "max",
    "lite",
    "neo",
]

EDITION_RE = re.compile(
    r"\b(" + "|".join(re.escape(phrase) for phrase in EDITION_PHRASES) + r")\b"
)
STORAGE_RE = re.compile(r"\b(\d{1,4})\s*(gb|tb)\b")
# RAM não é armazenamento: "256GB 8GB RAM", "8GB de memória", "RAM 12GB".
RAM_RE = re.compile(
    r"\b\d{1,4}\s*(?:gb|tb)\s*(?:de\s+)?(?:ram|memoria(?:\s+ram)?)\b"
    r"|\b(?:ram|memoria(?:\s+ram)?)\s*(?:de\s+)?\d{1,4}\s*(?:gb|tb)\b"
)
MM_RE = re.compile(r"\b(\d{2,3})\s*mm\b")

DAMAGE_PHRASES = [
    "tela trincada",
    "tela quebrada",
    "display trincado",
    "display quebrado",
    "vidro trincado",
    "bateria viciada",
    "bateria ruim",
    "sem face id",
    "sem touch",
    "sem camera",
    "defeito",
    "com detalhe",
    "com detalhes",
    "riscado",
    "amassado",
]

NON_NEW_PHRASES = {
    "used": ["usado", "semi novo", "seminovo", "usada", "com uso", "bateria 70"],
    "refurbished": ["recondicionado", "refurbished", "restaurado", "revisado"],
    "openbox": ["vitrine", "mostruario", "open box", "produto aberto", "sem lacre", "exposicao"],
}


def normalize_title(value: str | None) -> str:
    if not value:
        return ""
    text = unicodedata.normalize("NFKD", str(value)).encode("ascii", "ignore").decode("ascii")
    text = text.lower().replace("\xa0", " ").replace("–", " ").replace("—", " ")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    words = []
    for word in text.split():
        words.append(SYNONYMS.get(word, word))
    return " ".join(words)


def compact(value: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", "", normalize_title(value))


def canonical_gtin(value: str | None) -> str | None:
    if not value:
        return None
    digits = re.sub(r"\D", "", str(value))
    if len(digits) not in {8, 12, 13, 14}:
        return None
    body, check = digits[:-1], int(digits[-1])
    total = 0
    for index, char in enumerate(reversed(body)):
        weight = 3 if index % 2 == 0 else 1
        total += int(char) * weight
    expected = (10 - (total % 10)) % 10
    if expected != check:
        return None
    return digits.zfill(14)


def storage_values(text: str | None) -> set[int]:
    # Remove a RAM antes de procurar capacidade: "256GB 8GB RAM" é 256GB, não
    # um título multi-capacidade. Sem isso, quase todo anúncio de celular era
    # rejeitado comparando 8GB (RAM) com a capacidade do produto.
    cleaned = RAM_RE.sub(" ", normalize_title(text))
    values: set[int] = set()
    for match in STORAGE_RE.finditer(cleaned):
        number = int(match.group(1))
        if match.group(2) == "tb":
            number *= 1024
        values.add(number)
    if len(values) > 1:
        # Valores pequenos (8/12/16GB) convivendo com 128GB+ são RAM mesmo sem
        # a palavra "RAM" no título ("512GB 12 GB").
        large = {value for value in values if value >= 64}
        if large:
            values = large
    return values


def mm_values(text: str | None) -> set[int]:
    return {int(match.group(1)) for match in MM_RE.finditer(normalize_title(text))}


def editions(text: str | None) -> set[str]:
    normalized = normalize_title(text)
    compacted = compact(text)
    found: set[str] = set()
    for phrase in EDITION_PHRASES:
        pattern = rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])"
        if re.search(pattern, normalized):
            found.add(phrase)
            # Remove o trecho para "pro max" não virar {"pro", "max"}.
            normalized = re.sub(pattern, " ", normalized)

    # Variantes sem espaço: "iPhone16ProMax", "S24Ultra", "16Plus".
    # Permite dígito antes (16plus) e não deixa "pro" casar dentro de "promax".
    for phrase in EDITION_PHRASES:
        compact_phrase = compact(phrase)
        if not compact_phrase:
            continue
        pattern = rf"(?<![a-z]){re.escape(compact_phrase)}(?![a-z])"
        if re.search(pattern, compacted):
            found.add(phrase)
            compacted = re.sub(pattern, " ", compacted)
    return found


def _token_sequence_present(haystack: str, needle: str) -> bool:
    hay_tokens = haystack.split()
    needle_tokens = needle.split()
    if not needle_tokens:
        return False
    width = len(needle_tokens)
    for index in range(len(hay_tokens) - width + 1):
        if hay_tokens[index : index + width] == needle_tokens:
            return True
    return False


def has_plus_variant(model_key: str | None, title: str | None) -> bool:
    """Só conta ``+`` quando ele gruda no modelo (S24+, 13 Pro+).

    Um ``+`` solto no título costuma ser "50MP + 8MP" ou "aparelho + fone" e
    não pode mudar a edição do produto.
    """
    if not model_key or not title:
        return False
    plus_text = normalize_title(title.replace("+", " plus "))
    key_tokens = normalize_title(model_key)
    return _token_sequence_present(plus_text, f"{key_tokens} plus")


def has_attached_model_suffix(model_key: str | None, title: str, *, category: str) -> bool:
    """Detecta variantes coladas no modelo, como ``iPhone 16e``.

    O ``model_key`` "iphone 16" é prefixo de "iphone 16e", mas são aparelhos
    diferentes. Só rejeitamos uma **letra** colada ao número final do modelo
    (16e); palavras separadas são tratadas por ``editions``.

    Códigos de peça da Apple (``A3212``) e ``eSIM`` são removidos antes da
    checagem para a letra da variante não se confundir com o token seguinte
    (ex.: "iPhone 16e A3212 eSIM" virava "16eesim").
    """
    if (category or "").lower() not in {"iphone", "phone"}:
        return False
    key_text = normalize_title(re.sub(r"\d+(?:gb|tb)", "", model_key or ""))
    if not key_text:
        return False
    cleaned = normalize_title(title)
    cleaned = re.sub(r"\ba\d{3,5}\b", " ", cleaned)
    cleaned = re.sub(r"\besim\b", " ", cleaned)
    key_pattern = r"\s?".join(re.escape(part) for part in key_text.split())
    pattern = rf"(?<![a-z0-9]){key_pattern}\s?([a-z])(?![a-z0-9])"
    return bool(re.search(pattern, cleaned))


def detect_condition(title: str | None, extra_text: str | None = None) -> str:
    text = normalize_title(f"{title or ''} {extra_text or ''}")
    for condition, phrases in NON_NEW_PHRASES.items():
        if any(phrase in text for phrase in phrases):
            return condition
    if "lacrado" in text or "novo" in text:
        return "new"
    return "unknown"


@dataclass
class MatchResult:
    accepted: bool
    score: float
    reasons: list[str] = field(default_factory=list)

    def reject(self, reason: str) -> "MatchResult":
        self.accepted = False
        self.reasons.append(reason)
        return self


def match_offer(product: Product, offer: Offer) -> MatchResult:
    result = MatchResult(accepted=True, score=0.0)
    model_matched = False
    ean_matched = False

    product_text = f"{product.name} {product.model_key or ''}"
    product_norm = normalize_title(product_text)
    offer_norm = normalize_title(offer.title)
    if not offer_norm:
        return result.reject("título vazio")

    if LEADING_ACCESSORY_RE.search(offer_norm):
        return result.reject("título começa com peça/acessório")

    product_gtin = canonical_gtin(product.ean)
    offer_gtin = canonical_gtin(offer.ean)
    if product_gtin and offer_gtin:
        if product_gtin != offer_gtin:
            return result.reject(f"EAN diferente ({product_gtin} ≠ {offer_gtin})")
        result.score = 1.0
        result.reasons.append("EAN confere")
        ean_matched = True

    # model_key precisa aparecer por inteiro (ignorando espaços/hífens).
    model_key = product.model_key or _derive_model_key(product.name, product.storage_gb)
    if model_key:
        key_compact = compact(model_key)
        # Remove o armazenamento do model key para não exigir "128gb" duas vezes.
        # Usa a capacidade do produto para não comer o número do modelo:
        # "iphone 13 128 gb" -> "iphone13", e não "iphone".
        if product.storage_gb:
            key_compact = key_compact.replace(f"{product.storage_gb}gb", "")
        key_compact = re.sub(r"\d+(?:gb|tb)", "", key_compact)
        if key_compact and key_compact not in compact(offer.title):
            return result.reject(f"modelo diferente de '{model_key}'")
        if has_attached_model_suffix(
            model_key, offer.title, category=product.category
        ):
            return result.reject(
                f"variante do modelo colada ao número (ex.: '{model_key}e')"
            )
        # O modelo já casou; títulos colados ("iPhone13 128GB") não podem ser
        # rejeitados pela similaridade por tokens separados.
        result.score = max(result.score, 0.5)
        model_matched = True

    if product.storage_gb:
        offer_storage = storage_values(offer.title)
        if offer_storage and product.storage_gb not in offer_storage:
            readable = ", ".join(f"{n}GB" for n in sorted(offer_storage))
            return result.reject(f"armazenamento diferente ({product.storage_gb}GB ≠ {readable})")
        # Título com várias capacidades (128/256/512) mostra o preço da menor.
        # Só aceitamos quando o produto é justamente a menor capacidade.
        if len(offer_storage) > 1 and product.storage_gb != min(offer_storage):
            return result.reject(
                "título lista várias capacidades; preço tende à menor "
                f"({min(offer_storage)}GB)"
            )

    product_mm = mm_values(product_text)
    offer_mm = mm_values(offer.title)
    if product_mm and offer_mm and not (product_mm & offer_mm):
        return result.reject(
            f"tamanho diferente ({sorted(product_mm)}mm ≠ {sorted(offer_mm)}mm)"
        )

    # Acessórios e peças vêm antes da edição: "placa-mãe para 13 Pro Max"
    # não deve ser analisada como se fosse o aparelho.
    accessory_in_offer = _token_hits(accessory_tokens(), offer_norm)
    accessory_in_product = _token_hits(accessory_tokens(), product_norm)
    if accessory_in_offer and not accessory_in_product:
        return result.reject(f"acessório: {', '.join(sorted(accessory_in_offer))}")

    if re.search(
        r"\bpara\s+(apple|samsung|motorola|xiaomi|galaxy|iphone|celular|"
        r"smartphone|moto|redmi|poco|jbl|sony|amazfit|garmin)\b",
        offer_norm,
    ):
        return result.reject("título de acessório/peça ('para <marca/modelo>')")

    part_in_offer = _token_hits(PART_TOKENS, offer_norm)
    if part_in_offer and not _token_hits(PART_TOKENS, product_norm):
        return result.reject(f"anúncio de peças: {', '.join(sorted(part_in_offer))}")

    product_editions = editions(product_text)
    offer_editions = editions(offer.title)
    if (product.category or "").lower() in {"iphone", "phone"} and has_plus_variant(
        model_key, offer.title
    ):
        offer_editions.add("plus")
    if product_editions != offer_editions:
        return result.reject(
            f"edição diferente ({sorted(product_editions) or ['base']} ≠ "
            f"{sorted(offer_editions) or ['base']})"
        )

    floor = MIN_PRICE_BY_CATEGORY.get((product.category or "").lower())
    if floor and float(offer.price or 0) < floor:
        return result.reject(
            f"preço abaixo do piso de sanidade da categoria ({floor:.0f})"
        )

    score = _containment(product_norm, offer_norm)
    result.score = max(result.score, score)
    # Quando modelo/EAN já conferem, tokens colados ("iPhone13", "S24Ultra")
    # derrubam a contenção por espaço mas não são um anúncio diferente.
    if score < 0.45 and not (model_matched or ean_matched):
        return result.reject(f"similaridade baixa ({score:.2f})")

    result.reasons.append(f"similaridade {score:.2f}")
    result.reasons.append(f"condição {offer.condition}")
    return result


def _token_hits(tokens: set[str], normalized_text: str) -> set[str]:
    padded = f" {normalized_text} "
    return {token for token in tokens if f" {token} " in padded}


def accessory_tokens() -> set[str]:
    return ACCESSORY_TOKENS


def _containment(product_norm: str, offer_norm: str) -> float:
    product_tokens = set(product_norm.split())
    if not product_tokens:
        return 0.0
    offer_tokens = set(offer_norm.split())
    return len(product_tokens & offer_tokens) / len(product_tokens)


def _derive_model_key(name: str, storage_gb: int | None = None) -> str:
    text = normalize_title(name)
    text = STORAGE_RE.sub(" ", text)
    if storage_gb:
        text = text.replace(f"{storage_gb}gb", " ")
    filler = {
        "celular",
        "smartphone",
        "telefone",
        "fone",
        "de",
        "ouvido",
        "relogio",
        "digital",
        "smartwatch",
        "com",
        "para",
    }
    tokens = [token for token in text.split() if token not in filler]
    return " ".join(tokens[:6]).strip()


def same_product_title(a: str, b: str) -> bool:
    na, nb = normalize_title(a), normalize_title(b)
    if not na or not nb:
        return False
    if editions(a) != editions(b):
        return False
    if storage_values(a) and storage_values(b) and storage_values(a) != storage_values(b):
        return False
    return _containment(na, nb) >= 0.95


def find_damage(title: str) -> list[str]:
    text = normalize_title(title)
    found: list[str] = []
    for phrase in DAMAGE_PHRASES:
        start = 0
        while True:
            index = text.find(phrase, start)
            if index < 0:
                break
            prefix = text[max(0, index - 8) : index].strip()
            # "sem defeito" e "sem detalhes" são elogios, não avaria.
            if not prefix.endswith("sem"):
                found.append(phrase)
                break
            start = index + len(phrase)
    return found
