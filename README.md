# TF2 Skinport scanner

The `main/` directory contains the Stage 1 Live Sale Feed probe and the
current filtering prototype. The probe connects to Skinport and records raw
feed messages locally; it does not yet detect deals or send Discord alerts.

## Captured feed evidence

The uploaded capture includes a TF2 (`appid=440`) `listed` event for a
Strange Australium Black Box and TF2 `sold` events for other items. This
confirms TF2 listings were delivered by the feed during that capture, but
does not establish feed availability or reliability over time. The sanitized
listed payload is kept in `main/tests/fixtures/`; account and asset
identifiers were omitted.

The capture does not include an Unusual hat or a Professional Killstreak
weapon, so those category rules remain unimplemented. It also contains no
website discount badge to validate `referencePrice`.

## Filtering currently implemented

- Australium Weapons: TF2 listing whose observed weapon-slot `category`
  contains "weapon" and whose item name contains "Australium".
- Strange Weapons: TF2 weapon listing with the observed `quality` value
  "Strange".

The other configured categories are intentionally not classified until their
real TF2 feed metadata has been inspected. In particular, "Rare Collectibles"
needs a precise definition before it can be implemented.

`referencePrice` appeared in the supplied capture summary, but its equivalence
to Skinport's displayed reference price is unverified. Discount helpers accept
an explicit reference price and do not fall back to `suggestedPrice`. Prices
may be in cents; the percentage calculation is unit-independent as long as
both prices use the same unit.

## Run

```sh
cd main
python -m pip install -r requirements.txt
python main.py --appid 440 --max-messages 10
python -m unittest discover -s tests -v
```

The probe appends raw captures under `main/captured_payloads/`. Review and
sanitize captures before sharing them; this directory is git-ignored.
