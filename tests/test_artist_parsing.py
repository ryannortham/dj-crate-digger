from crate_digger.html_reporter import format_artist_list


def test_format_artist_list():
    db = None

    # Test cases for tricky formats
    assert (
        format_artist_list("Twin Diplomacy & it's murph", "", db)
        == '<a href="https://listen.tidal.com/search/artists?q=Twin%20Diplomacy" class="a-title">Twin Diplomacy</a> '  # noqa: E501
        '<a href="https://listen.tidal.com/search/artists?q=it%27s%20murph" class="a-title">it\'s murph</a>'  # noqa: E501
    )

    assert (
        format_artist_list("OMNOM pres. HYPERBEAM", "", db)
        == '<a href="https://listen.tidal.com/search/artists?q=HYPERBEAM" class="a-title">HYPERBEAM</a> '  # noqa: E501
        '<a href="https://listen.tidal.com/search/artists?q=OMNOM" class="a-title">OMNOM</a>'
    )

    assert (
        format_artist_list("Tchami x Malaa", "", db)
        == '<a href="https://listen.tidal.com/search/artists?q=Malaa" class="a-title">Malaa</a> '
        '<a href="https://listen.tidal.com/search/artists?q=Tchami" class="a-title">Tchami</a>'
    )

    # Test deduplication
    assert (
        format_artist_list("Artist A & Artist A", "", db)
        == '<a href="https://listen.tidal.com/search/artists?q=Artist%20A" class="a-title">Artist A</a>'  # noqa: E501
    )
