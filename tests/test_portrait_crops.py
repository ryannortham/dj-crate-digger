import json

import cv2
import numpy as np

from crate_digger.integrations.yunet import detect
from crate_digger.providers import portrait_crops
from crate_digger.ranking.corpus import Corpus


def test_no_faces_preserves_entire_artwork():
    _, data = cv2.imencode(".png", np.zeros((200, 300, 3), dtype=np.uint8))
    assert detect(data.tobytes()) == {"aspect": 1.5, "region": [0, 0, 1, 1], "faces": 0}


def test_duo_preserves_both_heads(monkeypatch):
    class Detector:
        def detect(self, image):
            return None, np.array([[30, 50, 30, 40], [180, 60, 30, 40]])

    monkeypatch.setattr(cv2.FaceDetectorYN, "create", lambda *args: Detector())
    _, data = cv2.imencode(".png", np.zeros((200, 300, 3), dtype=np.uint8))
    result = detect(data.tobytes())
    assert result["faces"] == 2
    x0, y0, x1, y1 = result["region"]
    assert x0 < 30 / 300 and x1 > 210 / 300
    assert y0 < 50 / 200 and y1 > 100 / 200


def test_backfill_caches_shared_urls_and_no_faces(db, monkeypatch):
    with db.connect() as conn:
        for name in ("One", "Two"):
            pid = db.people.get_or_create(conn, name)
            conn.execute(
                "INSERT INTO person_artwork VALUES (?, 'test', '1', ?, ?, 'matched', NULL, '2026-01-01')",
                (pid, name, "https://resources.tidal.com/image.jpg"),
            )
    calls = []
    monkeypatch.setattr(portrait_crops, "fetch", lambda url: calls.append(url) or b"image")
    geometry = {"aspect": 1, "region": [0, 0, 1, 1], "faces": 0}
    monkeypatch.setattr(portrait_crops, "detect", lambda data: geometry)
    assert portrait_crops.backfill(db)["processed"] == 1
    assert portrait_crops.backfill(db)["skipped"] == 1
    assert len(calls) == 1
    with db.read() as conn:
        assert (
            json.loads(conn.execute("SELECT geometry FROM portrait_crops").fetchone()[0])
            == geometry
        )

        corpus = Corpus(conn, db.settings.taste(conn), providers={"test": "Test"})
        assert corpus.person(pid)["artwork"][0]["crop"] == geometry
