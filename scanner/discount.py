"""Discount calculations for prices expressed in the same currency unit."""

from decimal import Decimal, InvalidOperation
from typing import Any


def discount_percentage(sale_price: Any, reference_price: Any) -> Decimal | None:
    """Return positive discount percent, or None for invalid prices.

    ``referencePrice`` was present in captured feed data, but its equivalence
    to the website's displayed reference price is not yet verified.
    """
    sale = _as_decimal(sale_price)
    reference = _as_decimal(reference_price)
    if sale is None or reference is None or reference <= 0 or sale < 0:
        return None
    return (reference - sale) * Decimal(100) / reference


def meets_discount_threshold(
    sale_price: Any,
    reference_price: Any,
    minimum_discount: Any = 18,
) -> bool:
    discount = discount_percentage(sale_price, reference_price)
    threshold = _as_decimal(minimum_discount)
    return (
        discount is not None
        and threshold is not None
        and threshold >= 0
        and discount >= threshold
    )


def price_from_cents(price: Any) -> Decimal | None:
    """Convert a valid non-negative feed price from cents to currency units."""
    cents = _as_decimal(price)
    if cents is None or cents < 0:
        return None
    return cents / Decimal(100)


def _as_decimal(value: Any) -> Decimal | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return number if number.is_finite() else None
