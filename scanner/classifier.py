"""Deterministic classification for the TF2 categories supported so far."""

from collections.abc import Mapping, Sequence


UNUSUAL_HATS = "unusual_hats"
AUSTRALIUM_WEAPONS = "australium_weapons"
STRANGE_WEAPONS = "strange_weapons"
PROFESSIONAL_KILLSTREAK_WEAPONS = "professional_killstreak_weapons"
RARE_COLLECTIBLES = "rare_collectibles"

DEFAULT_MONITORED_CATEGORIES = (
    UNUSUAL_HATS,
    AUSTRALIUM_WEAPONS,
    STRANGE_WEAPONS,
    PROFESSIONAL_KILLSTREAK_WEAPONS,
    RARE_COLLECTIBLES,
)

_IMPLEMENTED_CATEGORIES = frozenset({AUSTRALIUM_WEAPONS, STRANGE_WEAPONS})


def _is_weapon(listing: Mapping) -> bool:
    category = listing.get("category")
    return isinstance(category, str) and "weapon" in category.casefold()


def classify_listing(
    listing: Mapping,
    monitored_categories: Sequence[str] = DEFAULT_MONITORED_CATEGORIES,
) -> tuple[str, ...]:
    """Return matching implemented categories, without duplicate matches.

    The feed sample showed ``appid``, ``marketHashName``, ``quality`` and a
    weapon-slot ``category``. Australium is currently identified by its name
    because no dedicated attribute was present in that sample.
    """
    appid = listing.get("appid")
    if str(appid) != "440":
        return ()

    name = listing.get("marketHashName")
    if not isinstance(name, str):
        name = listing.get("name")
    if not isinstance(name, str):
        name = ""

    is_weapon = _is_weapon(listing)
    quality = listing.get("quality")
    quality_is_strange = isinstance(quality, str) and quality.casefold() == "strange"

    matches = []
    for category in dict.fromkeys(monitored_categories):
        if category not in _IMPLEMENTED_CATEGORIES or not is_weapon:
            continue
        if category == AUSTRALIUM_WEAPONS and "australium" in name.casefold():
            matches.append(category)
        elif category == STRANGE_WEAPONS and quality_is_strange:
            matches.append(category)
    return tuple(matches)
