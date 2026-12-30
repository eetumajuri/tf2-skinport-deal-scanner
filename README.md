# TF2 Skinport Deal Scanner

A Python scanner designed to surface potentially underpriced TF2 listings
from Skinport's live sale feed. It applies deterministic category and
Backpack.tf market-price rules, persists qualifying deals in SQLite, and sends
Discord webhook embeds.
It does not add listings to a Skinport cart or check out; verify live listings
and estimates before making your own purchase decision.

The scanner is intended to help find potential deals, not guarantee profit.
Listings can sell before a notification is read, category matching can be
imperfect, and Backpack.tf orders are not guaranteed to fill.

## Run

Requires Python 3.12 or newer.

```sh
python -m venv .venv
```

Activate the environment:

```powershell
.\.venv\Scripts\Activate.ps1
```

On Linux/macOS, use `source .venv/bin/activate`.

Then install requirements:

```sh
python -m pip install -r requirements.txt
```

Copy `.env.example` to `.env`:

```powershell
Copy-Item .env.example .env
```

On Linux/macOS, use `cp .env.example .env`.

Set `DISCORD_WEBHOOK_URL` in `.env`, then start the scanner:

```sh
python main.py
```

The scanner subscribes to `saleFeed` for app ID 440 using the documented
[Socket.IO MessagePack protocol](https://docs.skinport.com/websocket/sale-feed)
and re-sends `saleFeedJoin` after reconnecting.
It processes only `listed` events; `sold` events are counted but do not alert.
No REST requests are made in the listing path.

For each matching listing, the notification worker looks up the exact item and
Mann Co. Supply Crate Key in PriceDB. It compares the Skinport asking price to
the Backpack.tf buy and sell orders expressed in keys and refined metal. The
alert gate uses the more conservative buy-order value: listing price divided
by the item's buy-order key value. PriceDB is tried first; when it has no exact
item quote, the scanner falls back to Backpack.tf's Classifieds Search API using
`BACKPACK_TF_API_KEY`. Set that key in `.env` to enable direct order lookup.
Only listings at or below
`MAX_PRICE_PER_KEY` (default **1.55** in the configured feed currency) generate
notifications. The Discord embed reports the key's buy/sell ref values, both
item order prices, the computed cost per key, and the configured limit. Missing
or invalid market data suppresses an alert; Skinport's `referencePrice` is not
used. Price quotes are briefly cached and stored with pending notifications.
The specific Skinport listing URL is included as a visible Discord link.

Run the unit tests with:

```sh
python -m unittest discover -s tests -v
```

## Deal rules and current evidence

- Maximum cost defaults to **1.55 per key inclusive**. `CURRENCY=EUR` means
  €1.55/key, and `CURRENCY=USD` means $1.55/key.
- Optional `MIN_SALE_PRICE` and `MAX_SALE_PRICE` filter the listing's asking
  price in the configured currency (for example, `MAX_SALE_PRICE=50` for
  €50 when `CURRENCY=EUR`). Both limits are inclusive and unset by default.
- Skinport documents feed prices in cents. The scanner does not use
  `referencePrice` or `suggestedPrice`.
- The uploaded real TF2 sample confirmed `appid=440`, `eventType=listed`,
  `marketHashName`, `category`, `quality`, `productId`, `salePrice`, and
  `referencePrice`. A sanitized sample is in
  `tests/fixtures/tf2_strange_australium_listed.json`.
- Strange Weapons uses `quality=Strange` plus a weapon-slot category.
  Australium Weapons uses the observed weapon slot plus “Australium” in the
  item name.
- Unusual Hats uses `quality=Unusual` plus a hat/cosmetic slot. Professional
  Killstreak Weapons looks for that phrase in item metadata/tags on a weapon
  slot. These two rules are conservative heuristics and still need validation
  against real feed samples.
- Warpaints are matched by item metadata/name. Separate categories cover
  Strange Warpaints, Unusual Warpaints, and items matching both modifiers;
  combined items also match the general and corresponding modifier categories.
- Rare Collectibles has no safe general rule yet. Set
  `RARE_COLLECTIBLE_TERMS` to a pipe-separated list of item-name terms you
  explicitly want to monitor; it matches nothing by default.

## Configuration

All settings are read from `.env`:

| Variable | Default | Purpose |
| --- | --- | --- |
| `APP_ID` | `440` | TF2 app ID |
| `CURRENCY` | `EUR` | Feed currency |
| `LOCALE` | `en` | Feed locale |
| `MAX_PRICE_PER_KEY` | `1.55` | Inclusive alert limit per key, in `CURRENCY` (EUR or USD) |
| `MIN_SALE_PRICE` | unset | Optional inclusive minimum asking price in `CURRENCY` units |
| `MAX_SALE_PRICE` | unset | Optional inclusive maximum asking price in `CURRENCY` units |
| `MONITORED_CATEGORIES` | all ten | Comma-separated category keys |
| `RARE_COLLECTIBLE_TERMS` | empty | Pipe-separated item-name terms |
| `DISCORD_WEBHOOK_URL` | required | Discord webhook; keep private |
| `BACKPACK_TF_API_KEY` | unset | Backpack.tf WebAPI key; required only for direct order fallback when PriceDB has no exact quote |
| `DATABASE_PATH` | `data/deals.sqlite3` | Persistent dedupe/outbox database |

Supported category keys: `unusual_hats`, `australium_weapons`,
`strange_weapons`, `professional_killstreak_weapons`,
`strange_professional_killstreak_weapons`, `rare_collectibles`, `warpaints`,
`strange_warpaints`, `unusual_warpaints`, and `strange_unusual_warpaints`.
The Strange Professional Killstreak category requires both Strange quality
and Professional Killstreak metadata on a weapon.
`MONITORED_CATEGORIES` can disable categories without editing source.
Price bounds apply to `salePrice`; leave them blank for no absolute price
filter. Edit `.env` and restart the scanner to apply changes.

The SQLite database prevents duplicate alerts across restarts. Discord
delivery uses bounded retries and honors webhook rate-limit delays. Failed
notifications remain visible in the database outbox or are marked failed;
they do not stop feed reception. Logs include connection state and listing,
match, deal, duplicate, notification, and last-received counters.

Keep `.env` and captured raw feed dumps private; both are excluded from Git.
The calculator requires exact PriceDB item-name matches, and missing/out-of-date
market data is reported as unavailable rather than treated as a deal.
