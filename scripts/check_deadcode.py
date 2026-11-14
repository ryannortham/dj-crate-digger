"""Report unused production Python symbols with Vulture."""

from pathlib import Path

from vulture import Vulture


def check(root: Path) -> int:
    production = root / "crate_digger"
    analyser = Vulture(
        ignore_decorators=[
            "@app.*",
            "@router.*",
            "@server.tool",
            "@*.command",
            "@app.callback",
            "@field_validator",
            "@model_validator",
        ]
    )
    analyser.scavenge([production, root / "quality" / "vulture_allowlist.py"])
    findings = [
        item
        for item in analyser.get_unused_code(min_confidence=60)
        if item.filename.is_relative_to(production)
    ]
    for item in findings:
        print(item.get_report())
    return 1 if findings else int(analyser.exit_code)


if __name__ == "__main__":
    raise SystemExit(check(Path(__file__).resolve().parent.parent))
