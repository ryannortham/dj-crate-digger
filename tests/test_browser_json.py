"""The browser dependency compatibility layer must use the patched JSON parser."""

import importlib.metadata

import meteorjson
import orjson
import pytest


def test_browser_json_uses_patched_parser(monkeypatch):
    # Import the parsers without fetching a model from GitHub on a cold runner.
    monkeypatch.setenv("FPGEN_NO_INIT", "1")
    import camoufox.utils
    import fpgen.pkgman

    assert camoufox.utils.orjson is fpgen.pkgman.orjson is orjson is meteorjson
    with pytest.raises(importlib.metadata.PackageNotFoundError):
        importlib.metadata.version("orjson")
    assert orjson.loads(b'{"admin":false,"group:tkim2bobgfja6gmln7n":true}') == {
        "admin": False,
        "group:tkim2bobgfja6gmln7n": True,
    }
