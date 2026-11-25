"""Split lists into pages. Pages are numbered from 1."""


def paginate(items, page, size=10):
    """Return the items on the given page."""
    if page < 1:
        raise ValueError("page must be 1 or more")
    start = (page - 1) * size
    return items[start:start + size]


def total_pages(n_items, size=10):
    """Number of pages needed to show n_items."""
    if size < 1:
        raise ValueError("size must be positive")
    full, rest = divmod(n_items, size)
    return full + (1 if rest else 0)
