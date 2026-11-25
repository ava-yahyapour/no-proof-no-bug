from toykit.paging import paginate, total_pages


def test_first_page():
    assert paginate(list(range(25)), 1) == list(range(10))


def test_last_page_is_short():
    assert paginate(list(range(25)), 3) == [20, 21, 22, 23, 24]


def test_total_pages_rounds_up():
    assert total_pages(25, 10) == 3
    assert total_pages(20, 10) == 2
