# TF2 Skinport scanner — filtering prototype

This prototype contains only deterministic classification and discount
helpers. It does not connect to the feed or send Discord notifications yet.

Currently implemented categories:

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

Run the focused tests from this directory:

```sh
python -m unittest discover -s tests -v
```
