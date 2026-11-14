"""A native library exposed as a stable local collection instance."""

from __future__ import annotations

from crate_digger.collection.host_protocol import Snapshot
from crate_digger.collection.source import CollectionRead, CollectionSource


class RemoteCollection(CollectionSource):
    name = "remote"
    label = "Collection host"

    def __init__(self, hosts, instance: dict):
        self.hosts = hosts
        self.instance = instance

    @property
    def instance_id(self) -> str:
        return self.instance["id"]

    @property
    def collection_label(self) -> str:
        return self.instance["label"]

    def describe(self) -> str:
        return f"Collection host: {self.collection_label}"

    def read(self) -> CollectionRead:
        data = self.hosts.fetch(
            self.instance["connection_id"],
            f"/v1/collections/{self.instance['collection_id']}/snapshot",
        )
        snapshot = Snapshot.model_validate(data)
        return snapshot.collection_read(
            self.instance_id,
            self.instance["host_id"],
            self.instance["collection_id"],
            self.instance["last_capture"],
        )
