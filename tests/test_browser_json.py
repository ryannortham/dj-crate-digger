"""The browser dependency compatibility layer must use the patched JSON parser."""

import importlib.metadata

import meteorjson
import orjson
import pytest


def test_browser_json_uses_patched_parser():
    import camoufox.utils
    import fpgen

    assert camoufox.utils
    assert fpgen
    assert orjson is meteorjson
    with pytest.raises(importlib.metadata.PackageNotFoundError):
        importlib.metadata.version("orjson")
    assert orjson.loads(b'{"admin":false,"group:tkim2bobgfja6gmln7n":true}') == {
        "admin": False,
        "group:tkim2bobgfja6gmln7n": True,
    }
