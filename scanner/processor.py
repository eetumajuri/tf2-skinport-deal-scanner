"""Listing validation, category matching, and deal persistence."""

import logging
import sqlite3
from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any

from config import Config
from database.storage import DealStore
from scanner.classifier import classify_listing
from scanner.discount import discount_percentage, price_from_cents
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
        store: DealStore,
        notifications: Any,
        stats: ScannerStats,
    ):
        self._config = config
        self._store = store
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
                reference_price_field=self._config.reference_price_field,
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
                "salePrice=%r %s %s=%r",
                listing.name,
                listing.category,
                listing.quality,
                _tag_names(listing.raw),
                listing.sale_price,
                listing.currency,
                self._config.reference_price_field,
                listing.reference_price,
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

        discount = discount_percentage(listing.sale_price, listing.reference_price)
        if discount is None:
            log.warning(
                "No valid reference price for listing %s; skipping alert.",
                listing.listing_id,
            )
            return
        if discount < self._config.minimum_discount:
            log.info(
                "Matched TF2 listing below threshold: name=%r categories=%s "
                "salePrice=%r %s %s=%r discount=%.1f%% threshold=%.1f%%",
                listing.name,
                ", ".join(categories),
                listing.sale_price,
                listing.currency,
                self._config.reference_price_field,
                listing.reference_price,
                discount,
                self._config.minimum_discount,
            )
            return

        detected_at = datetime.now(timezone.utc).isoformat()
        deal = {
            "listing_id": listing.listing_id,
            "item_name": listing.name,
            "categories": categories,
            "sale_price": str(listing.sale_price),
            "reference_price": str(listing.reference_price),
            "discount_percent": str(discount),
            "currency": listing.currency,
            "listing_url": listing.listing_url,
            "detected_at": detected_at,
        }
        try:
            reserved = self._store.reserve(
                listing_id=deal["listing_id"],
                item_name=deal["item_name"],
                categories=deal["categories"],
                sale_price=deal["sale_price"],
                reference_price=deal["reference_price"],
                discount_percent=deal["discount_percent"],
                currency=deal["currency"],
                listing_url=deal["listing_url"],
                detected_at=deal["detected_at"],
            )
        except sqlite3.Error:
            log.exception(
                "Could not persist qualifying listing %s; no alert was queued.",
                listing.listing_id,
            )
            return

        if not reserved:
            self.stats.duplicates += 1
            return

        self.stats.deals_found += 1
        self._notifications.put_nowait(deal)
        log.info(
            "Deal queued: %s | %s | %.1f%% below %s",
            listing.name,
            ", ".join(categories),
            discount,
            self._config.reference_price_field,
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
