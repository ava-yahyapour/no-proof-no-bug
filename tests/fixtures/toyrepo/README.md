# toykit

Small helper functions used for practice.

## Paging

`paginate(items, page, size)` returns one page of items. Pages start at 1.
`total_pages(n_items, size)` is the number of pages needed.

## Math

`is_between(x, low, high)` is true when low <= x <= high (both ends included).
`ratio(part, whole)` returns part / whole, or 0.0 when whole is 0.

## Text

`initials(name)` returns the capital initials of a name, or "" for an empty name or None.
`slugify(title)` lowercases a title and joins its words with "-".
