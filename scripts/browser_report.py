"""Audit CI shard inventories against JUnit and report browser time."""

import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from xml.etree import ElementTree


def junit_key(node):
    path, _, rest = node.partition("::")
    base, sep, params = rest.partition("[")
    *classes, name = base.split("::")
    module = path.removesuffix(".py").replace("/", ".")
    return (".".join([module, *classes]), name + sep + params)


def report(root: Path):
    inventory = None
    seen = Counter()
    durations = {}
    starts, ends = [], []
    for path in sorted(root.rglob("inventory.json")):
        data = json.loads(path.read_text())
        if inventory is None:
            inventory = data["cases"]
        if inventory != data["cases"]:
            raise ValueError(f"Different collections in {path}")
        selected = data["selected"]
        seen.update(selected)
        suite = ElementTree.parse(path.with_name("pytest.xml")).find("testsuite")  # noqa: S314
        if suite is None or any(int(suite.get(k, "0")) for k in ("errors", "failures", "skipped")):
            raise ValueError(f"Incomplete test run for {path}")
        cases = suite.findall("testcase")
        keys = [(case.attrib["classname"], case.attrib["name"]) for case in cases]
        if Counter(keys) != Counter(map(junit_key, selected)):
            raise ValueError(f"JUnit differs from selected cases for {path}")
        times = {key: float(case.attrib["time"]) for key, case in zip(keys, cases, strict=True)}
        browser = [node for node in selected if inventory[node] == "browser"]
        if browser:
            start = datetime.fromisoformat(suite.attrib["timestamp"]).timestamp()
            starts.append(start)
            ends.append(start + float(suite.attrib["time"]))
            durations.update({node: times[junit_key(node)] for node in browser})
    if not inventory or seen != Counter(inventory.keys()) or not durations:
        raise ValueError("Missing or duplicate test cases across shards")
    print(f"Verified {len(seen)} cases including {len(durations)} browser cases.")
    print(f"Browser case time {sum(durations.values()):.1f}s")
    print(f"Browser pytest elapsed {max(ends) - min(starts):.1f}s excluding provisioning")
    for node in sorted(durations, key=durations.__getitem__, reverse=True)[:10]:
        print(f"{durations[node]:.2f}s  {node}")


if __name__ == "__main__":
    report(Path(sys.argv[1]))
