"""Run the TF2 Skinport listing scanner."""

import asyncio
import logging
import signal
import sqlite3
from collections.abc import Mapping
from decimal import Decimal

import aiohttp

from config import Config, ConfigError
from database.storage import DealStore
from notifications.discord import (
    DiscordNotifier,
    NotificationError,
    PermanentNotificationError,
)
from scanner.feed import SkinportFeed
from scanner.processor import ListingProcessor, ScannerStats
from scanner.profitability import MarketDataError, ProfitabilityCalculator

log = logging.getLogger("tf2_skinport_scanner")


async def _retry_later(
    queue: asyncio.Queue,
    deal: Mapping,
    delay: float,
    stop_event: asyncio.Event,
) -> None:
    try:
        await asyncio.wait_for(stop_event.wait(), timeout=delay)
    except asyncio.TimeoutError:
        await queue.put(dict(deal))


async def _notification_worker(
    queue: asyncio.Queue,
    store: DealStore,
    notifier: DiscordNotifier,
    profitability: ProfitabilityCalculator,
    minimum_net_profit_usd: Decimal,
    stats: ScannerStats,
    stop_event: asyncio.Event,
    retry_tasks: set[asyncio.Task],
) -> None:
    while True:
        deal = dict(await queue.get())
        try:
            if deal.get("profitability") is None:
                try:
                    estimate = await profitability.estimate(deal)
                    estimate["profit_target_usd"] = str(minimum_net_profit_usd)
                    buyout_profit = estimate.get("buy_order_profit_usd")
                    estimate["profit_target_met"] = str(
                        buyout_profit is not None
                        and Decimal(buyout_profit) >= minimum_net_profit_usd
                    )
                    deal["profitability"] = estimate
                    try:
                        store.save_profitability(deal["listing_id"], estimate)
                    except sqlite3.Error:
                        log.exception(
                            "Could not persist profit estimate for %s.",
                            deal["item_name"],
                        )
                except MarketDataError as exc:
                    deal["profitability"] = None
                    log.warning(
                        "Could not estimate profit for %s: %s",
                        deal["item_name"],
                        exc,
                    )
            await notifier.send(deal)
            store.mark_notified(deal["listing_id"])
            stats.notifications_sent += 1
            log.info("Discord notification sent for %s.", deal["item_name"])
        except PermanentNotificationError as exc:
            try:
                store.mark_failed(deal["listing_id"], str(exc))
            except sqlite3.Error:
                log.exception("Could not record permanent Discord failure.")
            log.error(
                "Discord rejected notification for %s: %s",
                deal["item_name"],
                exc,
            )
        except NotificationError as exc:
            try:
                store.record_retry(deal["listing_id"], str(exc))
            except sqlite3.Error:
                log.exception("Could not record Discord retry state.")
            log.error(
                "Discord notification for %s failed after retries; "
                "it remains in the SQLite outbox.",
                deal["item_name"],
            )
            retry = asyncio.create_task(
                _retry_later(queue, deal, 60, stop_event)
            )
            retry_tasks.add(retry)
            retry.add_done_callback(retry_tasks.discard)
        except sqlite3.Error:
            log.exception(
                "Discord delivered %s but its success state could not be stored.",
                deal["item_name"],
            )
        finally:
            queue.task_done()


async def _status_reporter(stats: ScannerStats, stop_event: asyncio.Event) -> None:
    while not stop_event.is_set():
        log.info(
            "status connected=%s messages=%d listed=%d TF2=%d matches=%d "
            "deals=%d duplicates=%d notifications=%d last=%s",
            stats.connected,
            stats.feed_messages,
            stats.listed_sales,
            stats.tf2_listings,
            stats.matching_items,
            stats.deals_found,
            stats.duplicates,
            stats.notifications_sent,
            stats.last_received_at or "never",
        )
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=30)
        except asyncio.TimeoutError:
            pass


async def run(config: Config) -> None:
    store = DealStore(config.database_path)
    try:
        await _run_with_store(config, store)
    finally:
        store.close()


async def _run_with_store(config: Config, store: DealStore) -> None:
    notifications: asyncio.Queue = asyncio.Queue()
    stats = ScannerStats()
    processor = ListingProcessor(config, store, notifications, stats)
    stop_event = asyncio.Event()
    retry_tasks: set[asyncio.Task] = set()

    pending_deals = store.pending()
    for pending_deal in pending_deals:
        notifications.put_nowait(pending_deal)
    if pending_deals:
        log.info("Restored pending Discord notifications from SQLite.")

    loop = asyncio.get_running_loop()
    for handled_signal in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(handled_signal, stop_event.set)
        except (NotImplementedError, RuntimeError):
            pass

    timeout = aiohttp.ClientTimeout(total=15)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        notifier = DiscordNotifier(session, config.discord_webhook_url)
        profitability = ProfitabilityCalculator(
            session,
            config.mannco_store_api_token,
        )
        feed = SkinportFeed(config, processor.handle_feed_message, stats)
        feed_task = asyncio.create_task(feed.run(stop_event))
        notification_task = asyncio.create_task(
            _notification_worker(
                notifications,
                store,
                notifier,
                profitability,
                config.minimum_net_profit_usd,
                stats,
                stop_event,
                retry_tasks,
            )
        )
        status_task = asyncio.create_task(_status_reporter(stats, stop_event))

        log.warning(
            "Discounts use %s. Verify this matches Skinport's displayed "
            "reference before relying on alerts.",
            config.reference_price_field,
        )
        try:
            await stop_event.wait()
        finally:
            stop_event.set()
            await feed.disconnect()
            feed_task.cancel()
            status_task.cancel()
            for task in (feed_task, status_task):
                try:
                    await task
                except asyncio.CancelledError:
                    pass
            try:
                await asyncio.wait_for(notifications.join(), timeout=15)
            except asyncio.TimeoutError:
                log.warning("Shutdown timed out waiting for queued notifications.")
            notification_task.cancel()
            try:
                await notification_task
            except asyncio.CancelledError:
                pass
            for retry_task in retry_tasks:
                retry_task.cancel()
            if retry_tasks:
                await asyncio.gather(*retry_tasks, return_exceptions=True)
    log.info("Scanner stopped.")


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    try:
        config = Config.from_environment()
        asyncio.run(run(config))
    except ConfigError as exc:
        log.error("%s", exc)
        return 2
    except KeyboardInterrupt:
        log.info("Shutdown requested.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
