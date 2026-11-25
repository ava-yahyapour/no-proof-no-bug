"""Small math helpers."""


def is_between(x, low, high):
    """True when low <= x <= high (both ends included)."""
    return low <= x <= high


def safe_div(a, b):
    """a / b, or 0.0 when b is 0."""
    if b == 0:
        return 0.0
    return a / b


def ratio(part, whole):
    """Share of part in whole, for example ratio(1, 4) == 0.25."""
    return safe_div(part, whole)
