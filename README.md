# TF2 Skinport Deal Scanner

A Python scanner designed to surface potentially underpriced TF2 listings
from Skinport's live sale feed. It applies deterministic category and discount
rules, persists qualifying deals in SQLite, and sends Discord webhook embeds.
It does not add listings to a Skinport cart or check out; verify live listings
and estimates before making your own purchase decision.

The scanner is intended to help find potential deals, not guarantee profit.
Listings can sell before a notification is read, category matching can be
imperfect, and the reference-price field still needs comparison against
Skinport's displayed discount.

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

For qualifying deals, the notification worker looks up the exact item and
Mann Co. Supply Crate Key in PriceDB, fetches the key's current Mannco.store
lowest sale price, and converts the Skinport price to USD using a published FX
rate when needed. It reports the PriceDB buy-price scenario (more conservative)
and sell-price scenario (indicative, not guaranteed to fill), after Mannco.store's
5% selling fee. The $1 withdrawal fee is intentionally excluded. Price data is
cached briefly and saved with pending notifications; an unavailable quote does
not suppress a deal alert.
Alerts also show PriceDB's Backpack.tf key buy/sell values in refined metal,
item values using both of those key rates, and the midpoint of the item's buy
and sell estimates. The bot buy quote is treated as an instant sale; the
midpoint is informational, not an instant-sale quote. Only PriceDB records
whose source is Backpack.tf are used.
The specific Skinport listing URL is included as a visible Discord link.

Run the unit tests with:

```sh
python -m unittest discover -s tests -v
```

## Deal rules and current evidence

- Minimum discount defaults to **17% inclusive**.
- Optional `MIN_SALE_PRICE` and `MAX_SALE_PRICE` filter the listing's asking
  price in the configured currency (for example, `MAX_SALE_PRICE=50` for
  €50 when `CURRENCY=EUR`). Both limits are inclusive and unset by default.
- The default reference field is `referencePrice`; `suggestedPrice` can be
  selected with `REFERENCE_PRICE_FIELD`. `referencePrice` appeared in the
  uploaded TF2 capture, but it has not yet been confirmed against the site's
  displayed discount badge. The scanner does not silently fall back between
  fields.
- Skinport documents feed prices in cents. The calculation is
  `(reference - sale) / reference * 100`; zero, missing, or invalid reference
  prices are ignored.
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
| `MIN_DISCOUNT_PERCENT` | `17` | Inclusive alert threshold |
| `MIN_NET_PROFIT_USD` | `0` | Informational target used in valuation; does not override the discount alert threshold |
| `MIN_SALE_PRICE` | unset | Optional inclusive minimum asking price in `CURRENCY` units |
| `MAX_SALE_PRICE` | unset | Optional inclusive maximum asking price in `CURRENCY` units |
| `MONITORED_CATEGORIES` | all six | Comma-separated category keys |
| `REFERENCE_PRICE_FIELD` | `referencePrice` | `referencePrice` or `suggestedPrice` |
| `RARE_COLLECTIBLE_TERMS` | empty | Pipe-separated item-name terms |
| `DISCORD_WEBHOOK_URL` | required | Discord webhook; keep private |
| `MANNCO_STORE_API_TOKEN` | unset | Mannco.store API token; required for key-resale estimates |
| `DATABASE_PATH` | `data/deals.sqlite3` | Persistent dedupe/outbox database |

Supported category keys: `unusual_hats`, `australium_weapons`,
`strange_weapons`, `professional_killstreak_weapons`,
`strange_professional_killstreak_weapons`, and `rare_collectibles`.
The Strange Professional Killstreak category requires both Strange quality
and Professional Killstreak metadata on a weapon.
`MONITORED_CATEGORIES` can disable categories without editing source.
Price bounds apply to `salePrice`, not `referencePrice`; leave them blank for
no absolute price filter. Edit `.env` and restart the scanner to apply changes.

The SQLite database prevents duplicate alerts across restarts. Discord
delivery uses bounded retries and honors webhook rate-limit delays. Failed
notifications remain visible in the database outbox or are marked failed;
they do not stop feed reception. Logs include connection state and listing,
match, deal, duplicate, notification, and last-received counters.

Keep `.env` and captured raw feed dumps private; both are excluded from Git.
Profit estimates need a Mannco.store API token with item-pricing access. Add it
as `MANNCO_STORE_API_TOKEN` in `.env`; do not share or commit it. The calculator
requires an exact PriceDB item-name match, and missing/out-of-date market data
is reported as unavailable rather than treated as profit.
