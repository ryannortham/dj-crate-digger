"""Owner names are validated at the shared boundary, including direct HTTP writes."""

import pytest
from fastapi.testclient import TestClient

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services
from crate_digger.text.validation import display_name


@pytest.mark.parametrize(
    "value",
    [
        "",
        "   ",
        "\u200d",
        "A\x00B",
        "A\nB",
        "A\tB",
        "A\u2028B",
        "A\u202eB",
        "A\u200bB",
        "A\ud800B",
        42,
        None,
    ],
)
def test_display_names_reject_blank_non_text_and_hidden_controls(value):
    with pytest.raises(ValueError):
        display_name(value, limit=120, label="Genre name")


@pytest.mark.parametrize(
    "value",
    [
        "Chase & Status",
        "Björk",
        "坂本龍一",
        "علي",
        "O'Flynn",
        "AC/DC",
        "👩‍🎤",
        '<img src=x onerror="alert(1)">',
        "House'); DROP TABLE tracks; --",
    ],
)
def test_display_names_preserve_unicode_and_literal_punctuation(value):
    assert display_name(f"  {value}  ", limit=120, label="Name") == value


@pytest.mark.parametrize(
    "resource", ["artist", "artist_variant", "genre", "genre_variant", "rename"]
)
@pytest.mark.parametrize("value", ["  ", "A\x00B", "A\u202eB", "A\u200bB", "A\u2028B", "A" * 201])
def test_api_rejects_invalid_names_without_changing_saved_rules(
    client: TestClient, resource, value
):
    auth = {"Authorization": "Bearer secret"}
    created = client.patch(
        "/api/genres", headers=auth, json={"resource": "bucket", "values": {"name": "House"}}
    )
    assert created.status_code == 200
    before_genres = client.get("/api/genres", headers=auth).json()
    before_names = client.get("/api/names", headers=auth).json()
    bid = next(b["id"] for b in before_genres["buckets"] if b["name"] == "House")
    if resource.startswith("artist"):
        response = client.put(
            "/api/names",
            headers=auth,
            json={
                "name": value if resource == "artist" else "Primary Artist",
                "variants": [value] if resource == "artist_variant" else [],
                "dry_run": False,
            },
        )
    else:
        values = {"name": value}
        if resource == "genre_variant":
            values["bucket_id"] = bid
        elif resource == "rename":
            values["id"] = bid
        response = client.patch(
            "/api/genres",
            headers=auth,
            json={
                "resource": "group" if resource == "genre_variant" else "bucket",
                "values": values,
            },
        )
    assert response.status_code == 422
    assert client.get("/api/names", headers=auth).json() == before_names
    assert client.get("/api/genres", headers=auth).json() == before_genres


@pytest.fixture
def client(tmp_path):
    from auth_helpers import create_owner_app as create_app

    services = Services(AppConfig.model_validate({"database": {"path": str(tmp_path / "db")}}))
    with TestClient(create_app(services, token="secret")) as result:
        yield result


def test_name_limits_and_variants_are_enforced_outside_http(tmp_path):
    services = Services(AppConfig.model_validate({"database": {"path": str(tmp_path / "db")}}))
    services.names_set("A" * 200, dry_run=False)
    services.genres_set("bucket", {"name": "G" * 120})
    with pytest.raises(ValueError):
        services.names_set("A" * 201, dry_run=False)
    with pytest.raises(ValueError):
        services.names_set("Artist", ["A"] * 51, dry_run=False)
    with pytest.raises(ValueError):
        services.genres_set("group", {"name": "G" * 121, "bucket_id": 1})
