"""Provider category lists are distinct from compound names and qualifier alternatives."""

import pytest

from crate_digger.genres.parsing import model_terms, parse_label


@pytest.mark.parametrize(
    "label,expected",
    [
        ("Drum & Bass", {"genres": ["Drum & Bass"]}),
        ("Drum and Bass / Jungle", {"genres": ["Drum and Bass", "Jungle"]}),
        ("R&B, Soul", {"genres": ["R&B", "Soul"]}),
        ("Drum&Bass / Jungle", {"genres": ["Drum&Bass", "Jungle"]}),
        ("Dance / Pop", {"genres": ["Dance", "Pop"]}),
        ("UK Garage / Bassline", {"genres": ["UK Garage", "Bassline"]}),
        ("Melodic House & Techno", {"genres": ["Melodic House", "Techno"]}),
        (
            "Melodic House&Techno / Electronica",
            {"genres": ["Melodic House", "Techno", "Electronica"]},
        ),
        ("140 / Deep Dubstep / Grime", {"genres": ["140", "Deep Dubstep", "Grime"]}),
        (
            "Hard Dance / Hardcore / Neo Rave",
            {"genres": ["Hard Dance", "Hardcore", "Neo Rave"]},
        ),
        (
            "Techno (Peak Time / Driving)",
            {"genres": ["Techno"], "qualifiers": ["Peak Time", "Driving"]},
        ),
        ("Trance (Main Floor)", {"genres": ["Trance"], "qualifiers": ["Main Floor"]}),
        ("House; Techno | Disco + House", {"genres": ["House", "Techno", "Disco"]}),
    ],
)
def test_parse_provider_category(label, expected):
    assert parse_label(label) == expected


def test_model_terms_preserve_raw_taxonomy_and_owner_compound_names():
    terms = [{"name": "Jazz & Funk", "external_id": "7", "specific": True, "parent": "Jazz"}]
    assert model_terms(terms, ["Jazz & Funk"]) == [{**terms[0], "genres": ["Jazz & Funk"]}]
    assert terms == [
        {"name": "Jazz & Funk", "external_id": "7", "specific": True, "parent": "Jazz"}
    ]
    assert parse_label("Jazz & Funk / House", ["Jazz & Funk"]) == {
        "genres": ["Jazz & Funk", "House"]
    }


def test_model_terms_apply_owner_mappings_without_rewriting_provider_labels():
    terms = [{"name": "Dance / Pop"}, {"name": "UKG"}]
    assert model_terms(terms, mappings={"pop": "Dance", "ukg": "UK Garage"}) == [
        {"name": "Dance / Pop", "genres": ["Dance"]},
        {"name": "UKG", "genres": ["UK Garage"]},
    ]
