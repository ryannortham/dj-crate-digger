"""Opt-in pytest plugin for disjoint, interleaved GitHub matrix jobs."""

import os

import pytest


def pytest_collection_modifyitems(config, items):
    index = int(os.environ["SHARD_INDEX"])
    count = int(os.environ["SHARD_COUNT"])
    if not 0 <= index < count:
        raise pytest.UsageError("Expected 0 <= SHARD_INDEX < SHARD_COUNT")
    # Spread expensive parametrised cases across runners without a stale file list.
    selected = items[index::count]
    keep = set(selected)
    config.hook.pytest_deselected(items=[item for item in items if item not in keep])
    items[:] = selected
