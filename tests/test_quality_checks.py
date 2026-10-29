"""The dead-code gate must fail closed while ignoring test-only references."""

from pathlib import Path
from runpy import run_path

CHECK = run_path(str(Path(__file__).resolve().parents[1] / "scripts/check_deadcode.py"))["check"]


def project(tmp_path: Path, source: str) -> Path:
    (tmp_path / "crate_digger").mkdir()
    (tmp_path / "crate_digger/example.py").write_text(source)
    (tmp_path / "tests").mkdir()
    (tmp_path / "quality").mkdir()
    (tmp_path / "quality/vulture_allowlist.py").write_text("")
    return tmp_path


def test_deadcode_reports_unused_production_function(tmp_path, capsys):
    root = project(tmp_path, "def abandoned():\n    return 1\n")
    assert CHECK(root) != 0
    assert "unused function 'abandoned'" in capsys.readouterr().out


def test_deadcode_does_not_let_test_callers_hide_unused_production(tmp_path, capsys):
    root = project(tmp_path, "def supported():\n    return 1\n")
    (root / "tests/test_example.py").write_text(
        "from crate_digger.example import supported\n"
        "def test_supported():\n    assert supported() == 1\n"
        "class TestDouble:\n    def external_callback(self):\n        pass\n"
    )
    assert CHECK(root) != 0
    assert "unused function 'supported'" in capsys.readouterr().out


def test_deadcode_rejects_unparseable_source(tmp_path):
    root = project(tmp_path, "def incomplete(\n")
    assert CHECK(root) != 0
