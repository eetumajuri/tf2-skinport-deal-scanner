

import argparse
import json
import logging
import os
import signal
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import socketio
from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("stage1_probe")

OUTPUT_DIR = Path(__file__).parent / "captured_payloads"
OUTPUT_DIR.mkdir(exist_ok=True)


def parse_args():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--appid",
        type=int,
        default=int(os.getenv("APP_ID", "440")),
        help="Steam appid to subscribe to. 440 = TF2, 730 = CS2 (default: 440)",
    )
    p.add_argument(
        "--currency",
        default=os.getenv("CURRENCY", "EUR"),
        help="Currency for pricing (default: EUR)",
    )
    p.add_argument(
        "--locale",
        default=os.getenv("LOCALE", "en"),
        help="Locale for localized fields (default: en)",
    )
    p.add_argument(
        "--max-messages",
        type=int,
        default=0,
        help="Exit automatically after N saleFeed messages (0 = run forever, Ctrl+C to stop)",
    )
    p.add_argument(
        "--out",
        default=str(OUTPUT_DIR / "tf2_raw_payloads.jsonl"),
        help="Where to append raw JSON payloads for Stage 2 analysis",
    )
    return p.parse_args()


def main():
    args = parse_args()
    out_path = Path(args.out)

    # Stats we can show live in the terminal so it's obvious whether
    # anything is actually arriving, and for which appid.
    stats = {
        "messages": 0,
        "listed_sales": 0,
        "sold_sales": 0,
        "other_sales": 0,
        "appid_seen": {},  # appid -> count, so we can tell if 440 shows up
        "connects": 0,
    }

    # timestamp_requests=False is required: Skinport blocks the default
    # Engine.IO timestamp query param (documented quirk).
    sio = socketio.Client(
        serializer="msgpack",
        timestamp_requests=False,
        reconnection=True,
        reconnection_delay=2,
        reconnection_delay_max=30,
        logger=False,
        engineio_logger=False,
    )

    @sio.event
    def connect():
        stats["connects"] += 1
        log.info(
            "Connected (attempt #%d). Joining saleFeed: appid=%s currency=%s locale=%s",
            stats["connects"], args.appid, args.currency, args.locale,
        )
        # Must be re-sent on every reconnect — the server does not
        # remember subscriptions across disconnects (per the docs).
        sio.emit(
            "saleFeedJoin",
            {"currency": args.currency, "locale": args.locale, "appid": args.appid},
        )

    @sio.event
    def connect_error(data):
        log.error("Connection failed: %s", data)

    @sio.event
    def disconnect():
        log.warning("Disconnected. python-socketio will attempt to reconnect automatically.")

    @sio.on("saleFeed")
    def on_sale_feed(result):
        stats["messages"] += 1
        received_at = datetime.now(timezone.utc).isoformat()

        if not isinstance(result, dict):
            log.warning("Unexpected saleFeed payload shape (not a dict): %r", type(result))
            return

        event_type = result.get("eventType", "<missing>")
        sales = result.get("sales", [])
        if not isinstance(sales, list):
            log.warning("Unexpected 'sales' shape (not a list): %r", type(sales))
            sales = []

        # Record every raw payload untouched, exactly as received, for
        # Stage 2 inspection. This is the whole point of this script.
        with out_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"received_at": received_at, "raw": result}) + "\n")

        for sale in sales:
            appid = sale.get("appid", "<missing>")
            stats["appid_seen"][appid] = stats["appid_seen"].get(appid, 0) + 1

            if event_type == "listed":
                stats["listed_sales"] += 1
            elif event_type == "sold":
                stats["sold_sales"] += 1
            else:
                stats["other_sales"] += 1
                log.warning("Unexpected eventType %r — fields: %s", event_type, list(sale.keys()))

            name = sale.get("marketHashName") or sale.get("name") or "<unknown>"
            sale_price = sale.get("salePrice")
            suggested = sale.get("suggestedPrice")
            log.info(
                "[%s] appid=%s %-55s salePrice=%s suggestedPrice=%s",
                event_type, appid, name[:55], sale_price, suggested,
            )

        if args.max_messages and stats["messages"] >= args.max_messages:
            log.info("Reached --max-messages=%d, disconnecting.", args.max_messages)
            sio.disconnect()

    def handle_sigint(signum, frame):
        log.info("Shutting down...")
        try:
            sio.disconnect()
        finally:
            print_summary()
            sys.exit(0)

    def print_summary():
        print("\n--- Stage 1 probe summary ---")
        print(f"saleFeed messages received : {stats['messages']}")
        print(f"  listed sales             : {stats['listed_sales']}")
        print(f"  sold sales               : {stats['sold_sales']}")
        print(f"  other/unexpected         : {stats['other_sales']}")
        print(f"appid breakdown            : {stats['appid_seen']}")
        print(f"raw payloads written to    : {out_path}")
        if args.appid not in stats["appid_seen"]:
            print(
                f"\nNOTE: no sales with appid={args.appid} were seen. Either TF2 has low\n"
                f"listing volume right now (try again / run longer), or the feed is not\n"
                f"honoring the appid filter the way the docs imply for this game.\n"
                f"Fields present on whatever DID come through are still useful — check\n"
                f"{out_path} to see what appid(s) actually arrived."
            )

    signal.signal(signal.SIGINT, handle_sigint)

    log.info("Connecting to wss://skinport.com ...")
    try:
        sio.connect(
            "https://skinport.com",
            transports=["websocket"],
            wait_timeout=20,
        )
    except Exception as exc:
        log.error("Could not connect: %s", exc)
        sys.exit(1)

    sio.wait()
    print_summary()


if __name__ == "__main__":
    main()
