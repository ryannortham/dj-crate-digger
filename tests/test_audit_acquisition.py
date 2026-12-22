from datetime import UTC, datetime, timedelta

from scripts.audit_acquisition import audit_args


def test_pillow_exception_is_specific_and_expires(tmp_path, capsys):
    package = tmp_path / "pillow-13.0.0.dist-info"
    package.mkdir()
    metadata = package / "METADATA"
    metadata.write_text("Name: Pillow\nVersion: 13.0.0\n")
    cutoff = datetime(2026, 12, 29, 4, tzinfo=UTC)
    before = cutoff - timedelta(seconds=1)
    normal = ["--path", str(tmp_path)]
    assert audit_args(tmp_path, before) == [*normal, "--ignore-vuln", "CVE-2026-137940"]
    assert cutoff.isoformat() in capsys.readouterr().out
    assert audit_args(tmp_path, cutoff) == normal
    assert audit_args(tmp_path, cutoff + timedelta(days=1)) == normal
    metadata.write_text("Name: Pillow\nVersion: 13.0.1\n")
    assert audit_args(tmp_path, before) == normal
    assert not capsys.readouterr().out
