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
    reference = _format_price(
        deal.get("reference_price"), deal.get("currency", "")
    )
    categories = ", ".join(
        category.replace("_", " ").title()
        for category in deal.get("categories", [])
    )
    discount = _decimal(deal.get("discount_percent"))
    discount_text = f"{discount:.1f}%" if discount is not None else "unknown"
    detected_at = deal.get("detected_at")
    fields = [
        {"name": "Category", "value": categories or "Uncategorized", "inline": True},
        {"name": "Sale price", "value": sale, "inline": True},
        {"name": "Reference price", "value": reference, "inline": True},
        {"name": "Discount", "value": discount_text, "inline": True},
    ]
    embed = {
        "title": str(deal.get("item_name", "TF2 listing"))[:256],
        "description": (
            "Potential deal meets the configured threshold. Verify the listing "
            "and reference price before purchase."
        ),
        "color": 0x2ECC71,
        "fields": fields,
        "footer": {"text": "Discount is calculated from the configured reference-price field."},
    }
    if isinstance(deal.get("listing_url"), str):
        embed["url"] = deal["listing_url"]
    if isinstance(detected_at, str):
        embed["timestamp"] = detected_at
    return {"username": "TF2 Skinport Scanner", "embeds": [embed]}


def _format_price(value: object, currency: object) -> str:
    amount = _decimal(value)
    if amount is None:
        return "Unavailable"
    amount /= Decimal(100)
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
