"""Listing validation, category matching, and deal persistence."""

import logging
from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any

from config import Config
from scanner.classifier import classify_listing
from scanner.discount import price_from_cents
from scanner.parser import ListingParseError, parse_listing

log = logging.getLogger(__name__)


class ScannerStats:
    def __init__(self):
        self.connected = False
        self.feed_messages = 0
        self.listed_sales = 0
        self.sold_sales = 0
        self.tf2_listings = 0
        self.matching_items = 0
        self.deals_found = 0
        self.duplicates = 0
        self.notifications_sent = 0
        self.last_received_at: str | None = None


class ListingProcessor:
    def __init__(
        self,
        config: Config,
        notifications: Any,
        stats: ScannerStats,
    ):
        self._config = config
        self._notifications = notifications
        self.stats = stats

    async def handle_feed_message(self, message: object) -> None:
        self.stats.feed_messages += 1
        if not isinstance(message, Mapping):
            log.warning("Ignoring malformed saleFeed message: expected an object.")
            return

        event_type = message.get("eventType")
        sales = message.get("sales")
        if not isinstance(sales, list):
            log.warning("Ignoring saleFeed message with a non-list 'sales' field.")
            return

        if event_type == "sold":
            self.stats.sold_sales += len(sales)
            return
        if event_type != "listed":
            log.warning("Ignoring unsupported saleFeed eventType %r.", event_type)
            return

        for sale in sales:
            self.stats.listed_sales += 1
            await self._process_listing(sale)

    async def _process_listing(self, raw_listing: object) -> None:
        self.stats.last_received_at = datetime.now(timezone.utc).isoformat()
        try:
            listing = parse_listing(
                raw_listing,
                app_id=self._config.app_id,
                default_currency=self._config.currency,
            )
        except ListingParseError as exc:
            log.warning("Ignoring malformed listing: %s", exc)
            return
        if listing is None:
            return

        self.stats.tf2_listings += 1
        categories = classify_listing(
            listing.raw,
            self._config.monitored_categories,
            self._config.rare_collectible_terms,
        )
        if not categories:
            log.info(
                "Unmatched TF2 listing: name=%r slot=%r quality=%r tags=%s "
                "salePrice=%r %s",
                listing.name,
                listing.category,
                listing.quality,
                _tag_names(listing.raw),
                listing.sale_price,
                listing.currency,
            )
            return
        self.stats.matching_items += 1

        if (
            self._config.minimum_sale_price is not None
            or self._config.maximum_sale_price is not None
        ):
            sale_price_units = price_from_cents(listing.sale_price)
            if sale_price_units is None:
                log.warning(
                    "Invalid sale price for %s; skipping configured price limits.",
                    listing.name,
                )
                return
            if (
                self._config.minimum_sale_price is not None
                and sale_price_units < self._config.minimum_sale_price
            ):
                return
            if (
                self._config.maximum_sale_price is not None
                and sale_price_units > self._config.maximum_sale_price
            ):
                return

        if "unusual_hats" in categories:
            log.info("Raw Unusual listing: %r", dict(listing.raw))

        detected_at = datetime.now(timezone.utc).isoformat()
        deal = {
            "listing_id": listing.listing_id,
            "item_name": listing.name,
            "quality": listing.quality,
            "market_tags": _tag_names(listing.raw),
            "categories": categories,
            "listing_texts": _tag_names(listing.raw)
            + tuple(
                value
                for field in ("name", "title", "text", "family", "version", "subCategory")
                if isinstance((value := listing.raw.get(field)), str)
            ),
            "sale_price": str(listing.sale_price),
            "currency": listing.currency,
            "listing_url": listing.listing_url,
            "detected_at": detected_at,
        }
        self._notifications.put_nowait(deal)
        log.info(
            "Market-price candidate queued: %s | %s",
            listing.name,
            ", ".join(categories),
        )


def _tag_names(listing: Mapping) -> tuple[str, ...]:
    tags = listing.get("tags")
    if not isinstance(tags, list):
        return ()
    return tuple(
        name
        for tag in tags
        if isinstance(tag, Mapping)
        and isinstance((name := tag.get("name")), str)
    )
