"""Small text helpers."""


def initials(name):
    """Capital initials of a name: initials("ada lovelace") == "AL"."""
    if not name:
        return ""
    return "".join(word[0].upper() for word in name.split())


def slugify(title):
    """Lowercase words joined by "-": slugify("Hello World") == "hello-world"."""
    words = []
    for word in title.split():
        words.append(word.lower())
    return "-".join(words)
