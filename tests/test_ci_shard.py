"""The matrix must partition the actual collected fixtures, including indirect launches."""

from types import SimpleNamespace

import pytest

from scripts.ci_shard import includes, pytest_collection_modifyitems, uses_browser


class Case:
    def __init__(self, nodeid, *fixtures, marked=False):
        self.nodeid = nodeid
        self.fixturenames = fixtures
        self.marked = marked

    def get_closest_marker(self, name):
        return name == "browser" and self.marked


def test_matrix_splits_after_classification_without_duplicates(monkeypatch):
    cases = [
        Case("tests/test_web_serving.py::test_assets"),
        Case("tests/test_source.py::test_submit", "browser_page", "web_playwright"),
        Case("tests/test_controls.py::test_audio[firefox]", "engine_page"),
        Case("tests/test_controls.py::test_audio[chromium]", "engine_page"),
        Case("tests/test_source.py::test_parse"),
        Case("tests/test_direct.py::test_direct", marked=True),
    ]
    selected = []
    for suite, count in (("browser", 3), ("backend", 2)):
        for index in range(count):
            monkeypatch.setenv("SHARD_INDEX", str(index))
            monkeypatch.setenv("SHARD_COUNT", str(count))
            options = {"suite": suite, "also": []}
            config = SimpleNamespace(
                getoption=options.get,
                hook=SimpleNamespace(pytest_deselected=lambda items: None),
            )
            items = cases.copy()
            pytest_collection_modifyitems(config, items)
            assert items and all(uses_browser(item) == (suite == "browser") for item in items)
            selected.extend(items)
    assert sorted(i.nodeid for i in selected) == sorted(i.nodeid for i in cases)
    assert not uses_browser(cases[0])
    assert all(map(uses_browser, [*cases[1:4], cases[-1]]))
    monkeypatch.setenv("SHARD_INDEX", "2")
    with pytest.raises(pytest.UsageError, match="SHARD_INDEX"):
        pytest_collection_modifyitems(config, cases)


def test_focused_extra_matches_only_complete_selector():
    node = "tests/test_example.py::test_play[firefox]"
    assert includes(node, node)
    assert includes(node, "tests/test_example.py")
    assert includes(node, "tests/test_example.py::test_play")
    assert not includes(node, "tests/test_example.py::test_pla")
