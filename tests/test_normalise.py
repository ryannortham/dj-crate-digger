from crate_digger.text.normalise import canonical_key, normalise_artist, normalise_title


def test_artist_order_and_features_are_normalised() -> None:
    assert normalise_artist("Artist A feat. Artist B") == "artist a artist b"
    assert normalise_artist("artist b & artist a") == "artist a artist b"


def test_title_strips_throwaway_mix_terms() -> None:
    assert normalise_title("Track Title (Original Mix)") == "track title"
    assert normalise_title("Track Title - Extended Mix") == "track title"


def test_title_preserves_remix_signal() -> None:
    assert normalise_title("Track Title (Underground Remix)") == "track title underground remix"


def test_canonical_key_matches_reordered_artists() -> None:
    assert (
        canonical_key("Artist A feat. Artist B", "Track Title (Original Mix)")[2]
        == canonical_key("artist b & artist a", "track title")[2]
    )
