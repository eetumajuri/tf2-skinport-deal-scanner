"""Deterministic classification for the TF2 categories supported so far."""

from collections.abc import Mapping, Sequence


UNUSUAL_HATS = "unusual_hats"
AUSTRALIUM_WEAPONS = "australium_weapons"
STRANGE_WEAPONS = "strange_weapons"
PROFESSIONAL_KILLSTREAK_WEAPONS = "professional_killstreak_weapons"
STRANGE_PROFESSIONAL_KILLSTREAK_WEAPONS = (
    "strange_professional_killstreak_weapons"
)
RARE_COLLECTIBLES = "rare_collectibles"
WARPAINTS = "warpaints"
STRANGE_WARPAINTS = "strange_warpaints"
UNUSUAL_WARPAINTS = "unusual_warpaints"
STRANGE_UNUSUAL_WARPAINTS = "strange_unusual_warpaints"

DEFAULT_MONITORED_CATEGORIES = (
    UNUSUAL_HATS,
    AUSTRALIUM_WEAPONS,
    STRANGE_WEAPONS,
    PROFESSIONAL_KILLSTREAK_WEAPONS,
    STRANGE_PROFESSIONAL_KILLSTREAK_WEAPONS,
    RARE_COLLECTIBLES,
    WARPAINTS,
    STRANGE_WARPAINTS,
    UNUSUAL_WARPAINTS,
    STRANGE_UNUSUAL_WARPAINTS,
)
LEGACY_DEFAULT_MONITORED_CATEGORIES = DEFAULT_MONITORED_CATEGORIES[:6]

_IMPLEMENTED_CATEGORIES = frozenset(DEFAULT_MONITORED_CATEGORIES)


def _is_weapon(listing: Mapping) -> bool:
    slots = _slot_values(listing)
    return any("weapon" in slot for slot in slots)


def _slot_values(listing: Mapping) -> tuple[str, ...]:
    values = [
        listing.get("category"),
        listing.get("title"),
    ]
    values.extend(_tag_names(listing, "cat"))
    return tuple(value.casefold() for value in values if isinstance(value, str))


def _tag_names(listing: Mapping, filter_type: str | None = None) -> tuple[str, ...]:
    tags = listing.get("tags")
    if not isinstance(tags, Sequence) or isinstance(tags, (str, bytes)):
        return ()
    names = []
    for tag in tags:
        if not isinstance(tag, Mapping):
            continue
        name = tag.get("name")
        if not isinstance(name, str):
            continue
        if filter_type is None or tag.get("filter_type") == filter_type:
            names.append(name)
    return tuple(names)


def _has_quality(listing: Mapping, quality: str) -> bool:
    top_level = listing.get("quality")
    if isinstance(top_level, str) and top_level.casefold() == quality:
        return True
    return any(
        name.casefold() == quality
        for name in _tag_names(listing, "quality")
    )


def classify_listing(
    listing: Mapping,
    monitored_categories: Sequence[str] = DEFAULT_MONITORED_CATEGORIES,
    rare_collectible_terms: Sequence[str] = (),
) -> tuple[str, ...]:
    """Return deterministic category matches, without duplicates.

    Strange and Australium rules use fields observed in the supplied TF2
    capture. Unusual and Professional Killstreak rules are conservative
    metadata/name heuristics pending representative captures. Rare
    Collectibles requires explicit configured name terms.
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
    text_fields = [
        listing.get(field)
        for field in (
            "marketHashName",
            "name",
            "title",
            "text",
            "type",
            "version",
            "versionType",
            "subCategory",
        )
    ]
    text_fields.extend(_tag_names(listing))
    normalized_text = " ".join(
        value.casefold() for value in text_fields if isinstance(value, str)
    )
    slot_text = " ".join(_slot_values(listing))
    quality_is_strange = _has_quality(listing, "strange")
    quality_is_unusual = _has_quality(listing, "unusual")
    is_hat_or_cosmetic = "hat" in slot_text or "cosmetic" in slot_text
    is_warpaint = "war paint" in normalized_text or "warpaint" in normalized_text
    warpaint_is_strange = quality_is_strange or (
        is_warpaint and "strange" in normalized_text
    )
    warpaint_is_unusual = quality_is_unusual or (
        is_warpaint and "unusual" in normalized_text
    )

    matches = []
    for category in dict.fromkeys(monitored_categories):
        if category not in _IMPLEMENTED_CATEGORIES:
            continue
        if category == UNUSUAL_HATS and quality_is_unusual and is_hat_or_cosmetic:
            matches.append(category)
        elif category == AUSTRALIUM_WEAPONS and is_weapon and "australium" in name.casefold():
            matches.append(category)
        elif category == STRANGE_WEAPONS and is_weapon and quality_is_strange:
            matches.append(category)
        elif (
            category == PROFESSIONAL_KILLSTREAK_WEAPONS
            and is_weapon
            and "professional killstreak" in normalized_text
        ):
            matches.append(category)
        elif (
            category == STRANGE_PROFESSIONAL_KILLSTREAK_WEAPONS
            and is_weapon
            and quality_is_strange
            and "professional killstreak" in normalized_text
        ):
            matches.append(category)
        elif category == RARE_COLLECTIBLES and any(
            term.casefold() in name.casefold()
            for term in rare_collectible_terms
            if term.strip()
        ):
            matches.append(category)
        elif category == WARPAINTS and is_warpaint:
            matches.append(category)
        elif (
            category == STRANGE_WARPAINTS
            and is_warpaint
            and warpaint_is_strange
        ):
            matches.append(category)
        elif (
            category == UNUSUAL_WARPAINTS
            and is_warpaint
            and warpaint_is_unusual
        ):
            matches.append(category)
        elif (
            category == STRANGE_UNUSUAL_WARPAINTS
            and is_warpaint
            and warpaint_is_strange
            and warpaint_is_unusual
        ):
            matches.append(category)
    return tuple(matches)
