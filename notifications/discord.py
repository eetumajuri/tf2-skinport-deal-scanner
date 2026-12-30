"""Asynchronous Discord webhook delivery with bounded retries."""

import asyncio
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation

import aiohttp


class NotificationError(RuntimeError):
    """Raised when a webhook notification could not be delivered."""


class PermanentNotificationError(NotificationError):
    """Raised for webhook responses that should not be retried."""


class DiscordNotifier:
    def __init__(
        self,
        session: aiohttp.ClientSession,
        webhook_url: str,
        max_attempts: int = 5,
    ):
        self._session = session
        self._webhook_url = webhook_url
        self._max_attempts = max_attempts

    async def send(self, deal: Mapping) -> None:
        payload = _embed_payload(deal)
        last_error = "unknown delivery error"

        for attempt in range(self._max_attempts):
            try:
                async with self._session.post(
                    self._webhook_url,
                    json=payload,
                    params={"wait": "true"},
                    allow_redirects=False,
                ) as response:
                    if 200 <= response.status < 300:
                        return
                    if response.status == 429:
                        retry_after = await _retry_after(response)
                        last_error = "Discord rate limit"
                        if attempt + 1 == self._max_attempts:
                            break
                        response.release()
                        await asyncio.sleep(retry_after)
                        continue
                    if response.status >= 500:
                        last_error = f"Discord server error {response.status}"
                    else:
                        raise PermanentNotificationError(
                            f"Discord rejected webhook with HTTP {response.status}."
                        )
            except PermanentNotificationError:
                raise
            except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                last_error = type(exc).__name__

            if attempt + 1 < self._max_attempts:
                await asyncio.sleep(min(2**attempt, 16))

        raise NotificationError(
            f"Discord delivery failed after {self._max_attempts} attempts: {last_error}."
        )


async def _retry_after(response: aiohttp.ClientResponse) -> float:
    header = response.headers.get("Retry-After")
    if header:
        try:
            return max(0.0, float(header))
        except ValueError:
            pass
    try:
        body = await response.json(content_type=None)
    except (aiohttp.ClientError, ValueError):
        return 2.0
    try:
        return max(0.0, float(body.get("retry_after", 2.0)))
    except (AttributeError, TypeError, ValueError):
        return 2.0


def _embed_payload(deal: Mapping) -> dict:
    sale = _format_price(deal.get("sale_price"), deal.get("currency", ""))
    categories = ", ".join(
        category.replace("_", " ").title()
        for category in deal.get("categories", [])
    )
    detected_at = deal.get("detected_at")
    fields = [
        {"name": "Category", "value": categories or "Uncategorized", "inline": True},
        {"name": "Sale price", "value": sale, "inline": True},
    ]
    profitability = deal.get("profitability")
    if isinstance(profitability, Mapping):
        fields.extend(_market_quote_fields(profitability, deal.get("currency", "")))
    elif profitability is None:
        fields.append(
            {
                "name": "Backpack.tf market quote",
                "value": "Unavailable.",
                "inline": False,
            }
        )
    listing_url = deal.get("listing_url")
    if isinstance(listing_url, str):
        fields.append(
            {
                "name": "Skinport listing",
                "value": f"[Open this exact item]({listing_url})",
                "inline": False,
            }
        )
    embed = {
        "title": str(deal.get("item_name", "TF2 listing"))[:256],
        "description": (
            "Potential deal is below the configured cost-per-key limit, "
            "based on Backpack.tf order prices from PriceDB."
        ),
        "color": 0x2ECC71,
        "fields": fields,
        "footer": {
            "text": "Backpack.tf buy orders are not guaranteed to fill. Prices can change."
        },
    }
    if isinstance(deal.get("listing_url"), str):
        embed["url"] = deal["listing_url"]
    if isinstance(detected_at, str):
        embed["timestamp"] = detected_at
    return {"username": "TF2 Skinport Scanner", "embeds": [embed]}


def _market_quote_fields(profitability: Mapping, currency: object) -> list[dict]:
    source = profitability.get("market_source")
    key_buy = _decimal(profitability.get("key_buy_ref"))
    key_sell = _decimal(profitability.get("key_sell_ref"))
    fields = []
    if isinstance(source, str):
        fields.append(
            {"name": "Market data source", "value": source, "inline": True}
        )
    fields.append(
        {
            "name": "Backpack.tf key price",
            "value": (
                f"Buy {key_buy} ref · sell {key_sell} ref per key"
                if key_buy is not None and key_sell is not None
                else "Key buy/sell quote unavailable."
            ),
            "inline": False,
        }
    )
    for side, label in (
        ("buy", "Item buy order (Backpack.tf)"),
        ("sell", "Item sell order (Backpack.tf)"),
    ):
        keys = _decimal(profitability.get(f"{side}_order_keys"))
        refs = _decimal(profitability.get(f"{side}_order_ref"))
        price_per_key = _decimal(
            profitability.get(f"{side}_order_price_per_key")
        )
        if keys is None or refs is None or price_per_key is None:
            value = "No valid quote."
        else:
            value = (
                f"{keys:.2f} keys ({refs:.2f} ref) · "
                f"{_format_amount(price_per_key, currency)}/key"
            )
        fields.append({"name": label, "value": value, "inline": False})

    cost = _decimal(profitability.get("buy_order_price_per_key"))
    limit = _decimal(profitability.get("alert_limit_per_key"))
    if cost is not None and limit is not None:
        fields.append(
            {
                "name": "Skinport cost per key (buy-order valuation)",
                "value": (
                    f"{_format_amount(cost, currency)}/key "
                    f"(alert limit: {_format_amount(limit, currency)}/key)"
                ),
                "inline": False,
            }
        )
    return fields


def _format_price(value: object, currency: object) -> str:
    amount = _decimal(value)
    if amount is None:
        return "Unavailable"
    amount /= Decimal(100)
    return _format_amount(amount, currency)


def _format_amount(amount: Decimal, currency: object) -> str:
    currency_code = str(currency or "")
    symbols = {"EUR": "€", "USD": "$", "GBP": "£"}
    symbol = symbols.get(currency_code, f"{currency_code} ")
    return f"{symbol}{amount:,.2f}"


def _decimal(value: object) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return parsed if parsed.is_finite() else None
