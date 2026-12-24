"""Validation and normalization for Skinport sale-feed listings."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, urlparse


class ListingParseError(ValueError):
    """Raised when a feed sale cannot safely be normalized."""


@dataclass(frozen=True)
class Listing:
    listing_id: str
    app_id: int
    name: str
    currency: str
    sale_price: Any
    reference_price: Any
    category: str
    quality: str
    listing_url: str | None
    raw: Mapping[str, Any]


def parse_listing(
    payload: object,
    app_id: int = 440,
    reference_price_field: str = "referencePrice",
    default_currency: str = "EUR",
) -> Listing | None:
    if not isinstance(payload, Mapping):
        raise ListingParseError("Sale payload is not an object.")

    raw_app_id = payload.get("appid")
    if isinstance(raw_app_id, bool):
        raise ListingParseError("Sale has no valid appid.")
    if isinstance(raw_app_id, int):
        parsed_app_id = raw_app_id
    elif isinstance(raw_app_id, str) and raw_app_id.isdecimal():
        parsed_app_id = int(raw_app_id)
    else:
        raise ListingParseError("Sale has no valid appid.")
    if parsed_app_id != app_id:
        return None

    name = payload.get("marketHashName") or payload.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ListingParseError("TF2 sale has no item name.")

    raw_id = _stable_id(payload)
    if raw_id is None:
        raise ListingParseError("TF2 sale has no stable productId or assetId.")

    currency = payload.get("currency", default_currency)
    if not isinstance(currency, str) or not currency.strip():
        currency = default_currency

    category = payload.get("category")
    quality = payload.get("quality")
    return Listing(
        listing_id=f"{parsed_app_id}:{raw_id}",
        app_id=parsed_app_id,
        name=name.strip(),
        currency=currency.strip().upper(),
        sale_price=payload.get("salePrice"),
        reference_price=payload.get(reference_price_field),
        category=category.strip() if isinstance(category, str) else "",
        quality=quality.strip() if isinstance(quality, str) else "",
        listing_url=_listing_url(payload.get("url")),
        raw=payload,
    )


def _stable_id(payload: Mapping[str, Any]) -> str | None:
    for field in ("productId", "assetId"):
        value = payload.get(field)
        if isinstance(value, bool):
            continue
        if (
            isinstance(value, (int, str))
            and str(value).strip()
            and str(value) != "0"
        ):
            return str(value).strip()
    return None


def _listing_url(value: object) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    value = value.strip()
    parsed = urlparse(value)
    if parsed.scheme or parsed.netloc:
        try:
            port = parsed.port
        except ValueError:
            return None
        if (
            parsed.scheme == "https"
            and parsed.hostname == "skinport.com"
            and parsed.username is None
            and parsed.password is None
            and port in (None, 443)
        ):
            return value
        return None
    return f"https://skinport.com/item/{quote(value, safe='-+')}"
