from crate_digger.text.normalise import normalise_artist
from crate_digger.text.recordings import recording_title


def test_artist_order_and_features_are_normalised() -> None:
    assert normalise_artist("Artist A feat. Artist B") == "artist a artist b"
    assert normalise_artist("artist b & artist a") == "artist a artist b"


def test_title_strips_throwaway_mix_terms() -> None:
    assert recording_title("Track Title (Original Mix)") == ("track title", ())
    assert recording_title("Track Title - Extended Mix") == ("track title", ())


def test_title_preserves_remix_signal() -> None:
    assert recording_title("Track Title (Underground Remix)") == (
        "track title",
        ("underground remix",),
    )
