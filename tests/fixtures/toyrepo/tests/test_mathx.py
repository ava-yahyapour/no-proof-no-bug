from toykit.mathx import is_between, ratio, safe_div


def test_is_between_includes_both_ends():
    assert is_between(1, 1, 5)
    assert is_between(5, 1, 5)
    assert not is_between(6, 1, 5)


def test_safe_div_by_zero():
    assert safe_div(3, 0) == 0.0


def test_ratio_quarter():
    assert ratio(1, 4) == 0.25
