from toykit.text import initials, slugify


def test_initials_two_words():
    assert initials("ada lovelace") == "AL"


def test_initials_empty_and_none():
    assert initials("") == ""
    assert initials(None) == ""


def test_slugify():
    assert slugify("Hello World") == "hello-world"
