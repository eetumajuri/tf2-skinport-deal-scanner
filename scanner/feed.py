"""Skinport Socket.IO feed connection with explicit reconnect handling."""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable

import socketio

from config import Config
from scanner.processor import ScannerStats

log = logging.getLogger(__name__)
FeedHandler = Callable[[object], Awaitable[None]]


class SkinportFeed:
    def __init__(
        self,
        config: Config,
        on_message: FeedHandler,
        stats: ScannerStats,
    ):
        self._config = config
        self._on_message = on_message
        self._stats = stats
        self._client = socketio.AsyncClient(
            serializer="msgpack",
            reconnection=False,
            timestamp_requests=False,
            logger=False,
            engineio_logger=False,
        )
        self._client.on("saleFeed", self._handle_sale_feed)
        self._client.on("connect", self._handle_connect)
        self._client.on("disconnect", self._handle_disconnect)
        self._client.on("connect_error", self._handle_connect_error)

    async def _handle_connect(self) -> None:
        self._stats.connected = True
        log.info("Connected to Skinport Live Sale Feed.")
        try:
            await self._client.emit(
                "saleFeedJoin",
                {
                    "currency": self._config.currency,
                    "locale": self._config.locale,
                    "appid": self._config.app_id,
                },
            )
        except Exception:
            self._stats.connected = False
            log.exception("Could not restore saleFeed subscription after connect.")
            await self._client.disconnect()
            return
        log.info(
            "Subscribed to saleFeed: appid=%s currency=%s locale=%s",
            self._config.app_id,
            self._config.currency,
            self._config.locale,
        )

    async def _handle_disconnect(self) -> None:
        self._stats.connected = False
        log.warning("Disconnected from Skinport Live Sale Feed.")

    async def _handle_connect_error(self, data: object) -> None:
        log.warning("Skinport connection failed: %s", data)

    async def _handle_sale_feed(self, message: object) -> None:
        await self._on_message(message)

    async def run(self, stop_event: asyncio.Event) -> None:
        retry_delay = 2
        while not stop_event.is_set():
            connected_at = time.monotonic()
            try:
                log.info("Connecting to Skinport Live Sale Feed.")
                await self._client.connect(
                    "https://skinport.com",
                    transports=["websocket"],
                    wait_timeout=20,
                )
                await self._client.wait()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning("Feed connection ended: %s", exc)
            finally:
                self._stats.connected = False
                if self._client.connected:
                    await self._client.disconnect()

            if stop_event.is_set():
                break

            if time.monotonic() - connected_at >= 60:
                retry_delay = 2
            else:
                retry_delay = min(retry_delay * 2, 30)
            log.info("Retrying Skinport feed in %s seconds.", retry_delay)
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=retry_delay)
            except asyncio.TimeoutError:
                pass

    async def disconnect(self) -> None:
        if self._client.connected:
            await self._client.disconnect()
