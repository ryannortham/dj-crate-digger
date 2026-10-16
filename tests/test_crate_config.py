import pytest
from pydantic import ValidationError

from crate_digger.app.config import ApiConfig


@pytest.mark.parametrize(
    "value",
    [
        "ftp://example.com",
        "https://user:pass@example.com",
        "https://example.com?token=secret",
        "https://example.com#token=secret",
        "https://example.com?",
        "https://example.com#",
        "http://",
        "http://example.com:bad",
        "https://example.com:99999",
        "https://bad host",
        "https://example.com\\secret",
        "https://example.com\n",
    ],
)
def test_crate_base_url_rejects_unsafe_or_invalid_addresses(value: str) -> None:
    with pytest.raises(ValidationError):
        ApiConfig(base_url=value)


def test_crate_base_url_normalises_trailing_slash_and_preserves_deployment_path() -> None:
    assert ApiConfig().base_url == "http://localhost:8000"
    assert ApiConfig(base_url="https://music.example/app/").base_url == "https://music.example/app"
